from typing import Optional
from fastapi import HTTPException, APIRouter, Depends, Response
from fastapi.responses import StreamingResponse
import io
import re
import zipfile
import logging
import time
from datetime import datetime, timedelta
import jwt
from pydantic import BaseModel
from sqlalchemy import func, literal_column
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from config import settings
from db.base import get_session
from db.models import (
    Album,
    FileMetadata,
    PhotoFavorite,
    PhotoVersion,
    UserAlbumPermission,
    AlbumCategory,
    PhotoFaceLink,
    FaceData,
    FaceEmbedding,
    User,
    Booking,
)
from services.aws_service import s3_client, invalidate_cdn
from botocore.exceptions import ClientError
from utils.utils import create_album_photos_json, hold_key, json_response, timed_album_photos
from utils.face_recog import chip_key_of
from services import smart_gallery
from services.reel_service import album_reels_json
from dependencies import (
    TOKEN_TYPE_TICKET,
    decode_token,
    is_admin_caller,
    oauth2_optional,
    preview_is_valid,
    require_admin,
    get_current_user,
    verify_token,
)
from services.proof_service import LOCKED_DETAIL

from routers.revisions.revisions_router import latest_revision

router = APIRouter()
AWS_BUCKET = settings.AWS_BUCKET
AWS_CLOUDFRONT_URL = settings.AWS_CLOUDFRONT_URL


def _refuse_if_locked(album):
    if album.proof_locked:
        raise HTTPException(status_code=403, detail=LOCKED_DETAIL)


def album_booking_number(session, album_id):
    """The booking a proof gallery belongs to, so clients can link to it."""
    return album_booking_numbers(session, [album_id]).get(album_id)


def album_booking_numbers(session, album_ids) -> dict:
    """album id -> number of its newest live booking, in a single query."""
    if not album_ids:
        return {}
    rows = (
        session.query(Booking.album_id, Booking.number)
        .filter(Booking.album_id.in_(list(album_ids)), Booking.cancelled_at.is_(None))
        .order_by(Booking.album_id, Booking.id.desc())
        .distinct(Booking.album_id)
        .all()
    )
    return {album_id: number for album_id, number in rows}


def _viewer(session, token):
    """The signed-in user behind an optional bearer token, or None."""
    if not token:
        return None
    try:
        data = verify_token(token, HTTPException(status_code=401))
    except HTTPException:
        return None
    if data.preview and not preview_is_valid(session, data):
        return None
    return session.query(User).filter_by(user_name=data.user_name).first()


def _first_photos(session, album_ids, per_album: int = 4) -> dict:
    """The first few photos of each album, all albums in one query."""
    if not album_ids:
        return {}
    ranked = (
        session.query(
            FileMetadata.id.label("id"),
            # physical order: the rows an unordered LIMIT 4 gave before, so no
            # album's preview changes
            func.row_number()
            .over(partition_by=FileMetadata.album_id, order_by=literal_column("file_metadata.ctid"))
            .label("rn"),
        )
        .filter(FileMetadata.album_id.in_(album_ids))
        .subquery()
    )
    rows = (
        session.query(FileMetadata)
        .join(ranked, ranked.c.id == FileMetadata.id)
        .filter(ranked.c.rn <= per_album)
        .order_by(FileMetadata.album_id, literal_column("file_metadata.ctid"))
        .all()
    )
    out: dict = {}
    for m in rows:
        out.setdefault(m.album_id, []).append(m)
    return out


def _has_permission(session, user, album) -> bool:
    owner = user.parent_user_id or user.id
    return session.query(UserAlbumPermission).filter_by(album_id=album.id, user_id=owner).first() is not None


def _download_totals(session, album_id: int, hidden) -> dict:
    """What Download all puts in the ZIP: every file except the hidden ones, whatever the viewer filters."""
    rows = session.query(FileMetadata.id, FileMetadata.size, FileMetadata.content_type).filter_by(album_id=album_id).all()
    return download_totals(rows, hidden)


def download_totals(rows, hidden) -> dict:
    kept = [r for r in rows if r.id not in hidden]
    return {
        "files": len(kept),
        "videos": sum(1 for r in kept if (r.content_type or "").startswith("video/")),
        "bytes": sum(r.size or 0 for r in kept),
    }


@router.get("/api/album/{album_slug}/")
def get_album(
    album_slug: str,
    secret: str = None,
    orientation: str = None,
    session: Session = Depends(get_session),
    token: Optional[str] = Depends(oauth2_optional),
):
    album = session.query(Album).filter_by(slug=album_slug).first()

    if album is None:
        raise HTTPException(status_code=404, detail="Album not found")
    me = _viewer(session, token)
    admin = bool(me and me.role == "admin")
    member = admin or bool(me and _has_permission(session, me, album))
    # signed-in clients see their own galleries; anyone else needs the share secret or a public album
    if not (member or album.public or (secret and secret == album.secret)):
        raise HTTPException(status_code=404, detail="Album not found")

    photos_query = session.query(FileMetadata).filter_by(album_id=album.id)
    if orientation:
        photos_query = photos_query.filter_by(orientation=orientation)
    file_metadata = photos_query.all()

    # an album made from a booking starts empty; the studio and its client still
    # need to open it (that's where the upload button lives)
    if not file_metadata and not member:
        raise HTTPException(status_code=404, detail="No images found in the album")

    # photos the studio hid in the smart review stay out of clients' galleries
    hidden = smart_gallery.hidden_photo_ids(session, album.id)
    if not admin:
        file_metadata = [m for m in file_metadata if m.id not in hidden]
    album_photos = create_album_photos_json(album_slug, file_metadata, album.proof_locked)
    highlights = moments = None
    if admin or album.smart_published:
        highlights = smart_gallery.highlight_filenames(session, album.id)
        moments = smart_gallery.moments_json(session, album.id)

    permissions_list = []
    if admin:
        grants = session.query(UserAlbumPermission.user_id).filter_by(album_id=album.id).all()
        people = {
            u.id: u
            for u in session.query(User).filter(User.id.in_([g[0] for g in grants]))
        }
        permissions_list = [
            {
                "user_id": user.id,
                "user_name": user.user_name,
                "full_name": user.full_name,
                "user_email": user.user_email,
            }
            for user in (people.get(g[0]) for g in grants)
            if user
        ]

    return json_response({
        "album_id": album.id,
        "album_name": album.name,
        "slug": album.slug,
        "image_count": album.image_count,
        "shared": album.shared,
        "upload": album.upload,
        "secret": album.secret if member else None,
        "public": bool(album.public),
        "face_detection": album.face_detection,
        "album_permissions": permissions_list,
        "album_photos": album_photos,
        "revision": latest_revision(session, album.id),
        "locked": bool(album.proof_locked),
        "booking_number": album_booking_number(session, album.id) if album.proof_locked else None,
        "download": _download_totals(session, album.id, hidden),
        "highlights": highlights,
        "moments": moments,
        "smart_published": bool(album.smart_published),
        # publishing a reel is its own switch, apart from smart_published
        "reels": album_reels_json(session, album.id, published_only=not admin),
    })


def _own_id(session, current_user) -> int:
    me = session.query(User).filter_by(user_name=current_user.user_name).first()
    if not me:
        raise HTTPException(status_code=401, detail="Account not found")
    return me.parent_user_id or me.id


@router.get("/api/albums/")
def get_all_albums(
    user_id: int = None,
    include_website: bool = False,
    session: Session = Depends(get_session),
    current_user=Depends(get_current_user),
    admin: bool = Depends(is_admin_caller),
):
    # website-management albums live under /website, not the client Albums list.
    # the /website CMS pages pass include_website=true to list them for linking.
    filters = [] if include_website else [Album.is_website.isnot(True)]
    # iOS always sends its own user_id; an admin should still see every album.
    # a client only ever gets their own, whatever user_id they pass
    user_id = None if admin else _own_id(session, current_user)
    if user_id:
        albums = (
            session.query(Album)
            .join(UserAlbumPermission, Album.id == UserAlbumPermission.album_id)
            .filter(UserAlbumPermission.user_id == user_id, *filters)
            .all()
        )
    else:
        albums = session.query(Album).filter(*filters).all()

    firsts = _first_photos(session, [a.id for a in albums])
    all_albums = []
    for album in albums:
        album_photos = create_album_photos_json(
            album.slug, firsts.get(album.id, []), album.proof_locked
        )

        all_albums.append(
            {
                "album_id": album.id,
                "album_name": album.name,
                "slug": album.slug,
                "image_count": album.image_count,
                "shared": album.shared,
                "upload": album.upload,
                "album_photos": album_photos,
                "locked": bool(album.proof_locked),
            }
        )

    return json_response(all_albums)


@router.get("/api/photos/")
def get_all_photos(
    user_id: int = None,
    orientation: str = None,
    session: Session = Depends(get_session),
    current_user=Depends(get_current_user),
    admin: bool = Depends(is_admin_caller),
):
    not_website = Album.is_website.isnot(True)
    user_id = None if admin else _own_id(session, current_user)
    if user_id:
        albums = (
            session.query(Album)
            .join(UserAlbumPermission, Album.id == UserAlbumPermission.album_id)
            .filter(UserAlbumPermission.user_id == user_id, not_website)
            .all()
        )
    else:
        albums = session.query(Album).filter(not_website).all()

    if not albums:
        return []
    photos_query = session.query(FileMetadata).filter(
        FileMetadata.album_id.in_([a.id for a in albums])
    )
    if orientation:
        photos_query = photos_query.filter_by(orientation=orientation)
    by_album: dict = {}
    for m in photos_query:
        by_album.setdefault(m.album_id, []).append(m)

    timed = []
    for album in albums:
        timed.extend(
            timed_album_photos(album.slug, by_album.get(album.id, []), album.proof_locked)
        )

    # chronological across every album, newest first
    timed.sort(key=lambda pair: pair[0], reverse=True)
    return json_response([photo for _, photo in timed])


@router.get("/api/album/{album_slug}/view")
async def view_shared_album(
    album_slug: str,
    secret: str = None,
    session: Session = Depends(get_session),
):
    """Public share view. A private album requires the matching secret (the
    one baked into the share link); a public album opens for anyone. Returns
    only gallery data — never permissions or client emails."""
    album = session.query(Album).filter_by(slug=album_slug).first()
    if not album:
        raise HTTPException(status_code=404, detail="Gallery not found")

    if not album.public:
        if not secret or secret != album.secret:
            raise HTTPException(
                status_code=403, detail="This gallery is private — open it from the share link."
            )

    hidden = smart_gallery.hidden_photo_ids(session, album.id)
    photos = [
        p for p in session.query(FileMetadata).filter_by(album_id=album.id).all() if p.id not in hidden
    ]
    return {
        "album_id": album.id,
        "album_name": album.name,
        "slug": album.slug,
        "image_count": album.image_count,
        "public": bool(album.public),
        "album_photos": create_album_photos_json(album.slug, photos, album.proof_locked),
        "locked": bool(album.proof_locked),
        "highlights": smart_gallery.highlight_filenames(session, album.id) if album.smart_published else None,
        "moments": smart_gallery.moments_json(session, album.id) if album.smart_published else None,
        "reels": album_reels_json(session, album.id, published_only=True),
    }


class VisibilityBody(BaseModel):
    public: bool


@router.patch("/api/album/{album_slug}/visibility")
async def set_album_visibility(
    album_slug: str,
    body: VisibilityBody,
    _admin=Depends(require_admin),
    session: Session = Depends(get_session),
):
    """Toggle whether the album is openable without the share secret (admin)."""
    album = session.query(Album).filter_by(slug=album_slug).first()
    if not album:
        raise HTTPException(status_code=404, detail="Album not found")
    album.public = body.public
    session.commit()
    return {"slug": album_slug, "public": bool(album.public)}


class RenameBody(BaseModel):
    name: str


@router.patch("/api/album/{album_slug}/name")
async def rename_album(
    album_slug: str,
    body: RenameBody,
    _admin=Depends(require_admin),
    session: Session = Depends(get_session),
):
    """Change the display name only; slug, S3 keys and share links stay put (admin)."""
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Album name can't be empty")
    if len(name) > 255:
        raise HTTPException(status_code=400, detail="Album name must be 255 characters or fewer")
    album = session.query(Album).filter_by(slug=album_slug).first()
    if not album:
        raise HTTPException(status_code=404, detail="Album not found")
    album.name = name
    session.commit()
    return {"slug": album.slug, "album_name": album.name}


@router.get("/api/album/{album_slug}/download/{filename:path}")
async def download_original(
    album_slug: str,
    filename: str,
    current_user=Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Presigned URL for the EXACT uploaded original. The CDN re-encodes to webp
    (browser Accept negotiation), which downloads as a damaged .jpg — this serves
    the raw S3 bytes with a download disposition instead. Scoped to the caller."""
    album = session.query(Album).filter_by(slug=album_slug).first()
    if not album:
        raise HTTPException(status_code=404, detail="Album not found")

    u = session.query(User).filter_by(user_name=current_user.user_name).first()
    if not u:
        raise HTTPException(status_code=401, detail="Unknown user")
    if u.role != "admin":
        allowed = (
            session.query(UserAlbumPermission)
            .filter_by(user_id=u.parent_user_id or u.id, album_id=album.id)
            .first()
        )
        if not allowed:
            raise HTTPException(status_code=403, detail="Not your album")
    _refuse_if_locked(album)

    url = s3_client.generate_presigned_url(
        "get_object",
        Params={
            "Bucket": AWS_BUCKET,
            "Key": f"{album_slug}/{filename}",
            "ResponseContentDisposition": f'attachment; filename="{filename}"',
        },
        ExpiresIn=3600,
    )
    return {"url": url}


class FavoriteBody(BaseModel):
    filename: str
    favorite: bool


def _album_for_user(album_slug: str, current_user, session: Session):
    """Resolve the album and confirm the caller may see it."""
    album = session.query(Album).filter_by(slug=album_slug).first()
    if not album:
        raise HTTPException(status_code=404, detail="Album not found")
    u = session.query(User).filter_by(user_name=current_user.user_name).first()
    if not u:
        raise HTTPException(status_code=401, detail="Unknown user")
    if u.role != "admin":
        allowed = (
            session.query(UserAlbumPermission)
            .filter_by(user_id=u.parent_user_id or u.id, album_id=album.id)
            .first()
        )
        if not allowed:
            raise HTTPException(status_code=403, detail="Not your album")
    return album, u


@router.get("/api/album/{album_slug}/favorites")
def list_favorites(
    album_slug: str,
    current_user=Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Filenames the signed-in client has starred in this album."""
    album, u = _album_for_user(album_slug, current_user, session)
    rows = (
        session.query(FileMetadata.filename)
        .join(PhotoFavorite, PhotoFavorite.photo_id == FileMetadata.id)
        .filter(PhotoFavorite.user_id == u.id, FileMetadata.album_id == album.id)
        .all()
    )
    return {"filenames": [r[0] for r in rows]}


@router.post("/api/album/{album_slug}/favorites")
async def set_favorite(
    album_slug: str,
    body: FavoriteBody,
    current_user=Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Star or unstar one photo for the signed-in client."""
    album, u = _album_for_user(album_slug, current_user, session)
    photo = (
        session.query(FileMetadata)
        .filter_by(album_id=album.id, filename=body.filename)
        .first()
    )
    if not photo:
        raise HTTPException(status_code=404, detail="Photo not found")

    existing = (
        session.query(PhotoFavorite)
        .filter_by(user_id=u.id, photo_id=photo.id)
        .first()
    )
    if body.favorite and not existing:
        session.add(
            PhotoFavorite(user_id=u.id, photo_id=photo.id, album_id=album.id)
        )
    elif not body.favorite and existing:
        session.delete(existing)
    session.commit()
    return {"filename": body.filename, "favorite": body.favorite}


@router.get("/api/album/{album_slug}/preview-originals")
async def preview_originals(
    album_slug: str,
    response: Response,
    current_user=Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Presigned full-resolution URLs for a proof-locked album's held originals,
    keyed by the proof filename. Only an admin-minted preview token gets them
    (the "Show as paid" view); a real client or admin session is refused."""
    if not current_user.preview:
        raise HTTPException(status_code=403, detail="Only available in a client preview")
    response.headers["Cache-Control"] = "private, no-store"
    album, _ = _album_for_user(album_slug, current_user, session)
    if not album.proof_locked or not album.hold_token:
        return {"originals": {}}
    # the links die with the preview token
    ttl = max(60, int((current_user.exp or 0) - time.time()))
    held = (
        session.query(FileMetadata)
        .filter(
            FileMetadata.album_id == album.id,
            FileMetadata.held.is_(True),
            FileMetadata.original_filename.isnot(None),
            ~FileMetadata.content_type.like("video/%"),
        )
        .all()
    )
    return {
        "originals": {
            m.filename: s3_client.generate_presigned_url(
                "get_object",
                Params={"Bucket": AWS_BUCKET, "Key": hold_key(album.slug, album.hold_token, m.original_filename)},
                ExpiresIn=ttl,
            )
            for m in held
        }
    }


@router.get("/api/album/{album_slug}/favorites/summary")
async def favorites_summary(
    album_slug: str,
    _admin=Depends(require_admin),
    session: Session = Depends(get_session),
):
    """Every client's picks for this album — what to retouch or print."""
    album = session.query(Album).filter_by(slug=album_slug).first()
    if not album:
        raise HTTPException(status_code=404, detail="Album not found")

    rows = (
        session.query(User.id, User.full_name, User.user_email, FileMetadata.filename)
        .join(PhotoFavorite, PhotoFavorite.user_id == User.id)
        .join(FileMetadata, FileMetadata.id == PhotoFavorite.photo_id)
        .filter(PhotoFavorite.album_id == album.id)
        .order_by(User.full_name)
        .all()
    )
    by_client: dict = {}
    for uid, name, email, filename in rows:
        entry = by_client.setdefault(
            uid, {"user_id": uid, "full_name": name, "user_email": email, "filenames": []}
        )
        entry["filenames"].append(filename)
    clients = list(by_client.values())
    return {"clients": clients, "total": sum(len(c["filenames"]) for c in clients)}


DOWNLOAD_SCOPE = "album-download"


class _ZipSink(io.RawIOBase):
    """Buffer zipfile writes into so the generator can flush them downstream.
    zipfile handles a non-seekable sink by emitting data descriptors."""

    def __init__(self):
        self._buf = bytearray()

    def writable(self):
        return True

    def write(self, b):
        self._buf += b
        return len(b)

    def drain(self) -> bytes:
        chunk = bytes(self._buf)
        del self._buf[:]
        return chunk


def _stream_zip(entries):
    """Yield a ZIP of (s3_key, name) built on the fly. Stored (not deflated) —
    photos and video are already compressed, so deflate only burns CPU — and
    streamed a chunk at a time so a multi-GB album never lands in memory."""
    sink = _ZipSink()
    with zipfile.ZipFile(sink, mode="w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
        for s3_key, name in entries:
            try:
                body = s3_client.get_object(Bucket=AWS_BUCKET, Key=s3_key)["Body"]
            except ClientError as e:
                logging.warning("zip: skipping %s (%s)", s3_key, e)
                continue
            with zf.open(name, mode="w") as dest:
                for chunk in body.iter_chunks(1024 * 1024):
                    dest.write(chunk)
                    data = sink.drain()
                    if data:
                        yield data
            data = sink.drain()
            if data:
                yield data
    yield sink.drain()


def _safe_zip_name(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "-", name).strip() or "gallery"
    return cleaned[:80]


@router.post("/api/album/{album_slug}/download-ticket")
async def create_download_ticket(
    album_slug: str,
    current_user=Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Short-lived, album-scoped ticket for the zip download. A browser
    navigation can't send an Authorization header, and putting the real
    session token in the URL would leak it into proxy logs."""
    album = session.query(Album).filter_by(slug=album_slug).first()
    if not album:
        raise HTTPException(status_code=404, detail="Album not found")

    u = session.query(User).filter_by(user_name=current_user.user_name).first()
    if not u:
        raise HTTPException(status_code=401, detail="Unknown user")
    if u.role != "admin":
        allowed = (
            session.query(UserAlbumPermission)
            .filter_by(user_id=u.parent_user_id or u.id, album_id=album.id)
            .first()
        )
        if not allowed:
            raise HTTPException(status_code=403, detail="Not your album")
    _refuse_if_locked(album)

    ticket = jwt.encode(
        {
            "sub": current_user.user_name,
            "album": album_slug,
            "scope": DOWNLOAD_SCOPE,
            "typ": TOKEN_TYPE_TICKET,
            "exp": datetime.utcnow() + timedelta(minutes=15),
        },
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )
    return {"ticket": ticket}


@router.get("/api/album/{album_slug}/download-all")
def download_album_zip(
    album_slug: str,
    ticket: str = None,
    secret: str = None,
    session: Session = Depends(get_session),
):
    """Every original in the album as one streamed zip. Authorized either by a
    download ticket (signed-in client) or the share secret / public flag, so a
    share-link visitor can grab the whole gallery too."""
    album = session.query(Album).filter_by(slug=album_slug).first()
    if not album:
        raise HTTPException(status_code=404, detail="Album not found")

    allowed = False
    if ticket:
        try:
            payload = decode_token(ticket, TOKEN_TYPE_TICKET)
            allowed = (
                payload.get("scope") == DOWNLOAD_SCOPE
                and payload.get("album") == album_slug
            )
        except jwt.PyJWTError:
            allowed = False
    if not allowed and (album.public or (secret and secret == album.secret)):
        allowed = True
    if not allowed:
        raise HTTPException(status_code=403, detail="Not authorized for this gallery")
    _refuse_if_locked(album)

    hidden = smart_gallery.hidden_photo_ids(session, album.id)
    photos = [
        p for p in session.query(FileMetadata).filter_by(album_id=album.id).all() if p.id not in hidden
    ]
    if not photos:
        raise HTTPException(status_code=404, detail="Nothing to download")

    entries = [(f"{album.slug}/{p.filename}", p.filename) for p in photos]
    zip_name = _safe_zip_name(album.name or album.slug)
    return StreamingResponse(
        _stream_zip(entries),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{zip_name}.zip"'},
    )


@router.delete("/api/album/delete/{album_slug}/")
async def delete_album(
    album_slug: str,
    _admin=Depends(require_admin),
    session: Session = Depends(get_session),
):
    try:
        album = session.query(Album).filter_by(slug=album_slug).first()
        if not album:
            raise HTTPException(status_code=404, detail="Album not found")
        album_id = album.id

        face_ids = {
            row[0]
            for row in session.query(PhotoFaceLink.face_id)
            .filter_by(album_id=album_id)
            .all()
            if row[0]
        }
        session.query(PhotoFaceLink).filter_by(album_id=album_id).delete()
        session.query(FaceEmbedding).filter_by(album_id=album_id).delete()
        session.flush()

        # of this album's people, which still appear elsewhere? one query, not N
        still_used = {
            row[0]
            for row in session.query(PhotoFaceLink.face_id)
            .filter(PhotoFaceLink.face_id.in_(face_ids))
            .distinct()
            .all()
        } if face_ids else set()
        orphaned = face_ids - still_used

        orphan_chips = []
        if orphaned:
            orphan_chips = [
                chip_key_of(fd)
                for fd in session.query(FaceData).filter(
                    FaceData.external_id.in_(orphaned)
                )
            ]
            session.query(FaceEmbedding).filter(
                FaceEmbedding.face_id.in_(orphaned)
            ).delete(synchronize_session=False)
            session.query(FaceData).filter(
                FaceData.external_id.in_(orphaned)
            ).delete(synchronize_session=False)

        session.query(UserAlbumPermission).filter_by(album_id=album_id).delete()
        session.query(AlbumCategory).filter_by(album_id=album_id).delete()

        # capture filenames before deleting the rows (objects expire after)
        filenames = [
            row[0]
            for row in session.query(FileMetadata.filename)
            .filter_by(album_id=album_id)
            .all()
        ]
        session.query(FileMetadata).filter_by(album_id=album_id).delete()
        session.query(Album).filter_by(id=album_id).delete()

        # DB is the source of truth — commit it before the slow S3 cleanup so a
        # storage hiccup can't leave the album half-deleted / un-deletable
        session.commit()

        # best-effort S3 cleanup, batched (delete_objects takes up to 1000 keys)
        # everything under the album's folder: earlier revisions, video posters
        # and held originals aren't in file_metadata
        listed = {f"{album_slug}/{fn}" for fn in filenames}
        try:
            for page in s3_client.get_paginator("list_objects_v2").paginate(
                Bucket=AWS_BUCKET, Prefix=f"{album_slug}/"
            ):
                listed.update(o["Key"] for o in page.get("Contents", []))
        except Exception as e:
            logging.error(f"album delete: listing the album folder failed: {e}")
        keys = [{"Key": k} for k in sorted(listed)]
        keys += [{"Key": k} for k in orphan_chips]
        for i in range(0, len(keys), 1000):
            try:
                s3_client.delete_objects(
                    Bucket=AWS_BUCKET, Delete={"Objects": keys[i : i + 1000]}
                )
            except Exception as e:
                logging.error(f"album delete: S3 cleanup failed: {e}")

        # purge the CDN so deleted images can't linger in CloudFront's cache and
        # reappear on a re-upload (the SIH thumbor/base64 URLs can't be targeted
        # by key prefix, so invalidate everything — deletes are infrequent)
        invalidate_cdn()

        return {"message": "Album deleted successfully."}

    except HTTPException:
        raise
    except IntegrityError as e:
        session.rollback()
        logging.error(f"ForeignKey violation: {e}")
        raise HTTPException(
            status_code=400, detail="Cannot delete data that is still referenced."
        )
    except Exception as e:
        logging.error(f"Error deleting album: {e}")
        session.rollback()
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/shared-albums/")
def get_shared_albums(_admin=Depends(require_admin), session: Session = Depends(get_session)):
    albums = session.query(Album).filter_by(shared=True).all()

    firsts = _first_photos(session, [a.id for a in albums])
    all_albums = []
    for album in albums:
        album_photos = create_album_photos_json(
            album.slug, firsts.get(album.id, []), album.proof_locked
        )

        all_albums.append(
            {
                "album_name": album.name,
                "slug": album.slug,
                "image_count": album.image_count,
                "shared": album.shared,
                "upload": album.upload,
                "album_photos": album_photos,
                "locked": bool(album.proof_locked),
            }
        )

    return json_response(all_albums)


@router.delete("/api/photo/delete/")
async def delete_photo(
    slug: str,
    photo_name: str,
    _admin=Depends(require_admin),
    session: Session = Depends(get_session),
):
    from db.models import PhotoFaceLink, FaceEmbedding

    album = session.query(Album).filter_by(slug=slug).first()

    if album is None:
        raise HTTPException(status_code=404, detail="Album not found")

    photo = (
        session.query(FileMetadata)
        .filter_by(album_id=album.id, filename=photo_name)
        .first()
    )
    if photo is None:
        raise HTTPException(status_code=404, detail="Photo not found")

    # the photo, its video poster, its held original and every earlier version
    names = {photo.filename} | {
        n
        for v in session.query(PhotoVersion).filter_by(photo_id=photo.id)
        for n in (v.filename, v.proof_filename)
        if n
    }
    stale = {f"{slug}/{n}" for n in names} | {f"{slug}/{photo.filename}.poster.jpg"}
    if album.hold_token:
        stale |= {hold_key(slug, album.hold_token, n) for n in names | {photo.original_filename} if n}

    # clear face references first — photo_face_link's FK has no cascade, so a
    # tagged photo (one assigned to a person) can't be deleted until these go
    session.query(PhotoFaceLink).filter_by(photo_id=photo.id).delete()
    session.query(FaceEmbedding).filter_by(photo_id=photo.id).delete()
    session.query(PhotoVersion).filter_by(photo_id=photo.id).delete()
    session.delete(photo)
    session.flush()

    album.image_count = max(0, album.image_count - 1)
    session.commit()

    try:
        s3_client.delete_objects(Bucket=AWS_BUCKET, Delete={"Objects": [{"Key": k} for k in sorted(stale)]})
    except Exception as e:
        logging.error(f"photo delete: S3 cleanup failed: {e}")

    return {"message": "Photo deleted successfully."}
