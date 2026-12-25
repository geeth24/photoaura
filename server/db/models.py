from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TIMESTAMP,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship
from pgvector.sqlalchemy import Vector

from db.base import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_name: Mapped[Optional[str]] = mapped_column(String(255), index=True)
    user_password: Mapped[Optional[str]] = mapped_column(String(255))
    full_name: Mapped[Optional[str]] = mapped_column(String(255))
    user_email: Mapped[Optional[str]] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), server_default="client")
    last_login_at: Mapped[Optional[datetime]] = mapped_column(TIMESTAMP)
    # set on a family member; album access comes from this user instead
    parent_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )


class MagicLink(Base):
    __tablename__ = "magic_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    token: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    purpose: Mapped[str] = mapped_column(String(20), server_default="login")
    expires_at: Mapped[datetime] = mapped_column(TIMESTAMP)
    used_at: Mapped[Optional[datetime]] = mapped_column(TIMESTAMP, nullable=True)
    # for verify-email links, which user_emails row to mark verified
    user_email_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("user_emails.id"), nullable=True
    )
    created_at: Mapped[Optional[datetime]] = mapped_column(
        TIMESTAMP, server_default=text("CURRENT_TIMESTAMP")
    )


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # one per sign-in; every rotation of that sign-in shares it
    family_id: Mapped[str] = mapped_column(String(32), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP, server_default=text("CURRENT_TIMESTAMP")
    )
    expires_at: Mapped[datetime] = mapped_column(TIMESTAMP)
    used_at: Mapped[Optional[datetime]] = mapped_column(TIMESTAMP, nullable=True)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(TIMESTAMP, nullable=True)
    device: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)


class UserEmail(Base):
    __tablename__ = "user_emails"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(TIMESTAMP, nullable=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[Optional[datetime]] = mapped_column(
        TIMESTAMP, server_default=text("CURRENT_TIMESTAMP")
    )


class Album(Base):
    __tablename__ = "album"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[Optional[str]] = mapped_column(String(255))
    slug: Mapped[Optional[str]] = mapped_column(String(255), index=True)
    location: Mapped[Optional[str]] = mapped_column(String(255))
    date: Mapped[Optional[str]] = mapped_column(String(255))
    image_count: Mapped[Optional[int]] = mapped_column(Integer)
    shared: Mapped[Optional[bool]] = mapped_column(Boolean)
    upload: Mapped[Optional[bool]] = mapped_column(Boolean)
    secret: Mapped[Optional[str]] = mapped_column(String(255))
    face_detection: Mapped[Optional[bool]] = mapped_column(Boolean)
    # website-management albums (category backings + standalone uploads) are
    # hidden from the client Albums + All Photos views; managed under /website
    is_website: Mapped[Optional[bool]] = mapped_column(Boolean, server_default="false")
    # public = openable by anyone; private (default) needs the share secret
    public: Mapped[Optional[bool]] = mapped_column(Boolean, server_default="false")
    # proof mode: clients only see watermarked proofs until the booking is paid
    proof_locked: Mapped[bool] = mapped_column(Boolean, server_default="false", default=False)
    # originals sit under {slug}/_hold/{hold_token}/ while locked; never sent to clients
    hold_token: Mapped[Optional[str]] = mapped_column(String(64))
    # smart gallery: null until scored, then scoring -> ready. Clients only see
    # highlights once published; touched = the studio chose, so delivery won't
    smart_state: Mapped[Optional[str]] = mapped_column(String(12))
    smart_published: Mapped[bool] = mapped_column(Boolean, server_default="false", default=False)
    smart_touched: Mapped[bool] = mapped_column(Boolean, server_default="false", default=False)

    photos: Mapped[list["FileMetadata"]] = relationship(
        back_populates="album", cascade="all, delete-orphan"
    )
    permissions: Mapped[list["UserAlbumPermission"]] = relationship(
        back_populates="album"
    )


class FileMetadata(Base):
    __tablename__ = "file_metadata"
    __table_args__ = (Index("ix_file_metadata_album_id_id", "album_id", "id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    album_id: Mapped[Optional[int]] = mapped_column(ForeignKey("album.id"))
    filename: Mapped[Optional[str]] = mapped_column(String(255))
    content_type: Mapped[Optional[str]] = mapped_column(String(50))
    size: Mapped[Optional[int]] = mapped_column(BigInteger)
    width: Mapped[Optional[int]] = mapped_column(Integer)
    height: Mapped[Optional[int]] = mapped_column(Integer)
    upload_date: Mapped[Optional[datetime]] = mapped_column(TIMESTAMP)
    exif_data: Mapped[Optional[Any]] = mapped_column(JSON)
    blur_data_url: Mapped[Optional[str]] = mapped_column(Text)
    orientation: Mapped[Optional[str]] = mapped_column(String(10))
    description: Mapped[Optional[str]] = mapped_column(Text)
    tags: Mapped[Optional[list[str]]] = mapped_column(ARRAY(Text))
    # 1 for the original delivery; each revision that touches the photo bumps it
    # and stores the file under a new name (IMG_1234_v2.jpg), so every client
    # and cache picks up the new pixels without any URL tricks
    version: Mapped[int] = mapped_column(Integer, server_default="1", default=1)
    # filename stem without any _vN suffix, lowercased — what revisions match on
    base_name: Mapped[Optional[str]] = mapped_column(String(255), index=True)
    revision_number: Mapped[Optional[int]] = mapped_column(Integer)
    # set while the album is proof-locked: filename is the proof, this is the held original
    original_filename: Mapped[Optional[str]] = mapped_column(String(255))
    held: Mapped[bool] = mapped_column(Boolean, server_default="false", default=False)

    album: Mapped[Optional["Album"]] = relationship(back_populates="photos")


class PhotoScores(Base):
    """Per-photo scores from the face service plus what the album-wide
    selection pass decided. The studio's manual picks live in their own
    columns so a re-run never overwrites them."""

    __tablename__ = "photo_scores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    photo_id: Mapped[int] = mapped_column(
        ForeignKey("file_metadata.id", ondelete="CASCADE"), unique=True
    )
    album_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("album.id", ondelete="CASCADE"), index=True
    )
    # raw, from the face service
    aesthetic: Mapped[Optional[float]] = mapped_column(Float)
    sharpness: Mapped[Optional[float]] = mapped_column(Float)
    clipped_highlights: Mapped[Optional[float]] = mapped_column(Float)
    clipped_shadows: Mapped[Optional[float]] = mapped_column(Float)
    exposure_mean: Mapped[Optional[float]] = mapped_column(Float)
    clip: Mapped[Optional[Any]] = mapped_column(Vector(768))
    # derived by the selection pass
    technical: Mapped[Optional[float]] = mapped_column(Float)
    people: Mapped[Optional[float]] = mapped_column(Float)
    main_faces: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    combined: Mapped[Optional[float]] = mapped_column(Float)
    stack_id: Mapped[Optional[int]] = mapped_column(Integer, index=True)
    is_stack_best: Mapped[bool] = mapped_column(Boolean, server_default="false", default=False)
    in_highlights: Mapped[bool] = mapped_column(Boolean, server_default="false", default=False)
    review_reason: Mapped[Optional[str]] = mapped_column(String(16))
    # the studio's say: add/remove a highlight, keep/hide a review photo, pin a stack's best
    manual_highlight: Mapped[Optional[str]] = mapped_column(String(8))
    review_override: Mapped[Optional[str]] = mapped_column(String(8))
    best_pinned: Mapped[bool] = mapped_column(Boolean, server_default="false", default=False)
    # the moment this photo sits in (album_moments.key); null without a capture time
    moment_key: Mapped[Optional[str]] = mapped_column(String(12))


class AlbumMoment(Base):
    """A stretch of the shoot found by the selection pass. Times, counts and the
    cover are read off the photos, so a hidden or deleted photo never leaves a
    stale range behind; only the name and its order live here."""

    __tablename__ = "album_moments"
    __table_args__ = (UniqueConstraint("album_id", "key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    album_id: Mapped[int] = mapped_column(ForeignKey("album.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(12))
    ordinal: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(String(80))
    # the studio typed this name; re-selection keeps it
    label_custom: Mapped[bool] = mapped_column(Boolean, server_default="false", default=False)


class AlbumRevision(Base):
    """A batch of re-edited photos pushed to an album after delivery."""

    __tablename__ = "album_revisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    album_id: Mapped[int] = mapped_column(ForeignKey("album.id", ondelete="CASCADE"), index=True)
    number: Mapped[int] = mapped_column(Integer)  # 2 = first revision; 1 is the original delivery
    note: Mapped[Optional[str]] = mapped_column(Text)
    photo_count: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    created_at: Mapped[Optional[datetime]] = mapped_column(
        TIMESTAMP, server_default=text("CURRENT_TIMESTAMP")
    )
    notified_at: Mapped[Optional[datetime]] = mapped_column(TIMESTAMP)


class PhotoVersion(Base):
    """Every file a photo has been, so an earlier edit is never lost."""

    __tablename__ = "photo_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    photo_id: Mapped[int] = mapped_column(
        ForeignKey("file_metadata.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column(Integer)
    filename: Mapped[str] = mapped_column(String(255))
    size: Mapped[Optional[int]] = mapped_column(BigInteger)
    width: Mapped[Optional[int]] = mapped_column(Integer)
    height: Mapped[Optional[int]] = mapped_column(Integer)
    revision_number: Mapped[Optional[int]] = mapped_column(Integer)
    uploaded_at: Mapped[Optional[datetime]] = mapped_column(TIMESTAMP)
    # watermarked copy shown in compare while the album is locked
    proof_filename: Mapped[Optional[str]] = mapped_column(String(255))


class AppVersion(Base):
    """Per-platform update policy the mobile apps check on launch."""

    __tablename__ = "app_versions"

    platform: Mapped[str] = mapped_column(String(20), primary_key=True)  # ios | android
    min_version: Mapped[Optional[str]] = mapped_column(String(20))  # below this = must update
    latest_version: Mapped[Optional[str]] = mapped_column(String(20))  # below this = nudge
    store_url: Mapped[Optional[str]] = mapped_column(String(512))
    message: Mapped[Optional[str]] = mapped_column(Text)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        TIMESTAMP, server_default=text("CURRENT_TIMESTAMP")
    )


class UserAlbumPermission(Base):
    __tablename__ = "user_album_permissions"
    __table_args__ = (Index("ix_user_album_permissions_user_album", "user_id", "album_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    album_id: Mapped[Optional[int]] = mapped_column(ForeignKey("album.id"), index=True)

    user: Mapped[Optional["User"]] = relationship()
    album: Mapped[Optional["Album"]] = relationship(back_populates="permissions")


class ClientFile(Base):
    """A downloadable deliverable (e.g. a zip of originals) the photographer
    attaches to a client. Optionally tied to an album. Stored raw in S3 and
    served to the client via a presigned download URL."""

    __tablename__ = "client_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    album_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("album.id"), nullable=True
    )
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    s3_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    size: Mapped[Optional[int]] = mapped_column(BigInteger)
    content_type: Mapped[Optional[str]] = mapped_column(String(100))
    created_at: Mapped[Optional[datetime]] = mapped_column(
        TIMESTAMP, server_default=text("CURRENT_TIMESTAMP")
    )


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[Optional[str]] = mapped_column(String(255))
    slug: Mapped[Optional[str]] = mapped_column(String(255))


class AlbumCategory(Base):
    __tablename__ = "album_categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    album_id: Mapped[Optional[int]] = mapped_column(ForeignKey("album.id"), unique=True)
    category_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("categories.id"), unique=True
    )

    album: Mapped[Optional["Album"]] = relationship()
    category: Mapped[Optional["Category"]] = relationship()


class CategoryPhoto(Base):
    """A website category curated as an ordered set of individual photos,
    referencing file_metadata by id — so a category can mix photos pulled
    from any client album with standalone website-only uploads, with no
    duplication. Supersedes the one-album-per-category link for display."""

    __tablename__ = "category_photos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", ondelete="CASCADE")
    )
    photo_id: Mapped[int] = mapped_column(
        ForeignKey("file_metadata.id", ondelete="CASCADE")
    )
    sort_order: Mapped[int] = mapped_column(Integer, server_default="0")


class PhotoFavorite(Base):
    """A photo a client picked out of their gallery. The photographer uses the
    picks to know what to retouch, print, or put in an album."""

    __tablename__ = "photo_favorites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    photo_id: Mapped[int] = mapped_column(
        ForeignKey("file_metadata.id", ondelete="CASCADE")
    )
    album_id: Mapped[Optional[int]] = mapped_column(ForeignKey("album.id", ondelete="CASCADE"))
    created_at: Mapped[Optional[datetime]] = mapped_column(
        TIMESTAMP, server_default=text("CURRENT_TIMESTAMP")
    )

    __table_args__ = (
        UniqueConstraint("user_id", "photo_id", name="uq_photo_favorite"),
    )


class FaceData(Base):
    __tablename__ = "face_data"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[Optional[str]] = mapped_column(String(255))
    external_id: Mapped[Optional[str]] = mapped_column(String(255), unique=True)
    # quality of the chosen key-face crop; higher = better
    key_score: Mapped[Optional[float]] = mapped_column(Float)
    # the embedding the chip was cropped from, and the S3 key it lives at.
    # null chip_key = legacy chip at faces/{external_id}.jpg
    key_embedding_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("face_embedding.id", ondelete="SET NULL", use_alter=True)
    )
    chip_key: Mapped[Optional[str]] = mapped_column(String(255))


class PhotoFaceLink(Base):
    __tablename__ = "photo_face_link"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    photo_id: Mapped[Optional[int]] = mapped_column(ForeignKey("file_metadata.id"), index=True)
    face_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("face_data.external_id"), index=True
    )
    album_id: Mapped[Optional[int]] = mapped_column(ForeignKey("album.id"), index=True)


class FaceEmbedding(Base):
    __tablename__ = "face_embedding"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    photo_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("file_metadata.id", ondelete="CASCADE")
    )
    album_id: Mapped[Optional[int]] = mapped_column(ForeignKey("album.id"))
    # cluster assignment — set once an embedding is grouped into a person
    face_id: Mapped[Optional[str]] = mapped_column(ForeignKey("face_data.external_id"))
    embedding: Mapped[Optional[Any]] = mapped_column(Vector(512))
    det_score: Mapped[Optional[float]] = mapped_column(Float)
    bbox: Mapped[Optional[Any]] = mapped_column(JSON)
    pose: Mapped[Optional[Any]] = mapped_column(JSON)
    # faces an admin merged share a group; reclustering keeps them together
    manual_group: Mapped[Optional[str]] = mapped_column(String(32), index=True)
    created_at: Mapped[Optional[datetime]] = mapped_column(
        TIMESTAMP, server_default=text("CURRENT_TIMESTAMP")
    )


class AlbumReel(Base):
    """A rendered highlight reel (music-video MP4) for an album."""

    __tablename__ = "album_reels"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    album_id: Mapped[int] = mapped_column(
        ForeignKey("album.id", ondelete="CASCADE"), index=True
    )
    aspect: Mapped[str] = mapped_column(String(8))  # 9:16 | 16:9
    s3_key: Mapped[str] = mapped_column(String(255))
    duration: Mapped[Optional[float]] = mapped_column(Float)
    created_at: Mapped[Optional[datetime]] = mapped_column(
        TIMESTAMP, server_default=text("CURRENT_TIMESTAMP")
    )
    status: Mapped[str] = mapped_column(String(16), server_default="rendering")  # rendering | ready | failed
    # clients see a reel only once it's ready and published
    published: Mapped[bool] = mapped_column(Boolean, server_default="false", default=False)


class Video(Base):
    __tablename__ = "videos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    title: Mapped[Optional[str]] = mapped_column(String(255))
    s3_key: Mapped[Optional[str]] = mapped_column(String(255))
    content_type: Mapped[Optional[str]] = mapped_column(String(50))
    size: Mapped[Optional[int]] = mapped_column(BigInteger)
    upload_date: Mapped[Optional[datetime]] = mapped_column(
        TIMESTAMP, server_default=text("CURRENT_TIMESTAMP")
    )

    revisions: Mapped[list["VideoRevision"]] = relationship(back_populates="video")


class VideoRevision(Base):
    __tablename__ = "video_revisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    video_id: Mapped[Optional[int]] = mapped_column(ForeignKey("videos.id"))
    s3_key: Mapped[Optional[str]] = mapped_column(String(255))
    version: Mapped[Optional[int]] = mapped_column(Integer)
    upload_date: Mapped[Optional[datetime]] = mapped_column(
        TIMESTAMP, server_default=text("CURRENT_TIMESTAMP")
    )
    permanent_storage: Mapped[Optional[bool]] = mapped_column(
        Boolean, server_default=text("false")
    )

    video: Mapped[Optional["Video"]] = relationship(back_populates="revisions")


class Booking(Base):
    """A client booking: the signed contract and the payments against it."""

    __tablename__ = "bookings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(20), server_default="draft", index=True)
    client_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    client_phone: Mapped[Optional[str]] = mapped_column(String(50))

    event_type: Mapped[Optional[str]] = mapped_column(String(100))
    event_date: Mapped[Optional[date]] = mapped_column(Date)
    start_time: Mapped[Optional[str]] = mapped_column(String(5))
    end_time: Mapped[Optional[str]] = mapped_column(String(5))
    location: Mapped[Optional[str]] = mapped_column(Text)

    package_key: Mapped[str] = mapped_column(String(50))
    package_name: Mapped[Optional[str]] = mapped_column(String(255))
    hours: Mapped[Optional[float]] = mapped_column(Float)
    includes_video: Mapped[bool] = mapped_column(Boolean, server_default="false", default=False)
    # studio only uses the photos with the client's permission
    private_photos: Mapped[bool] = mapped_column(Boolean, server_default="false", default=False)
    photographer: Mapped[str] = mapped_column(String(20), server_default="geeth", default="geeth")
    # standard (10/40/50) | full | half | custom, with custom percents in payment_split
    payment_plan: Mapped[str] = mapped_column(String(20), server_default="standard", default="standard")
    payment_split: Mapped[Optional[Any]] = mapped_column(JSON)
    revisions: Mapped[Optional[int]] = mapped_column(Integer)
    hourly_rate_cents: Mapped[Optional[int]] = mapped_column(Integer)
    total_fee_cents: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    fee_overridden: Mapped[bool] = mapped_column(Boolean, server_default="false", default=False)

    details_for_client: Mapped[Optional[str]] = mapped_column(Text)
    notes_internal: Mapped[Optional[str]] = mapped_column(Text)

    # the exact contract the client reviews; re-rendered when terms change
    contract_version: Mapped[Optional[str]] = mapped_column(String(20))
    contract_markdown: Mapped[Optional[str]] = mapped_column(Text)
    contract_hash: Mapped[Optional[str]] = mapped_column(String(64))
    contract_rendered_at: Mapped[Optional[datetime]] = mapped_column(TIMESTAMP)
    sent_at: Mapped[Optional[datetime]] = mapped_column(TIMESTAMP)

    signed_at: Mapped[Optional[datetime]] = mapped_column(TIMESTAMP)
    signed_name: Mapped[Optional[str]] = mapped_column(String(255))
    signed_ip: Mapped[Optional[str]] = mapped_column(String(64))
    signed_user_agent: Mapped[Optional[str]] = mapped_column(Text)
    signed_consent: Mapped[Optional[str]] = mapped_column(Text)
    signed_version: Mapped[Optional[str]] = mapped_column(String(20))
    signed_hash: Mapped[Optional[str]] = mapped_column(String(64))
    pdf_key: Mapped[Optional[str]] = mapped_column(String(512))

    album_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("album.id", ondelete="SET NULL"), index=True
    )
    delivered_at: Mapped[Optional[datetime]] = mapped_column(TIMESTAMP)
    unlocked_at: Mapped[Optional[datetime]] = mapped_column(TIMESTAMP)
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(TIMESTAMP)
    cancel_reason: Mapped[Optional[str]] = mapped_column(Text)
    reminders_off: Mapped[bool] = mapped_column(Boolean, server_default="false", default=False)
    created_at: Mapped[Optional[datetime]] = mapped_column(
        TIMESTAMP, server_default=text("CURRENT_TIMESTAMP")
    )
    updated_at: Mapped[Optional[datetime]] = mapped_column(TIMESTAMP)

    payments: Mapped[list["BookingPayment"]] = relationship(
        back_populates="booking", cascade="all, delete-orphan", order_by="BookingPayment.id"
    )


class BookingPayment(Base):
    """One scheduled payment (retainer / event day / final) or an extra charge."""

    __tablename__ = "booking_payments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    booking_id: Mapped[int] = mapped_column(
        ForeignKey("bookings.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(20))  # retainer | event_day | final | extra
    label: Mapped[str] = mapped_column(String(255))
    percent: Mapped[Optional[int]] = mapped_column(Integer)
    amount_cents: Mapped[int] = mapped_column(Integer)
    received_cents: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    received_at: Mapped[Optional[datetime]] = mapped_column(TIMESTAMP)
    method: Mapped[Optional[str]] = mapped_column(String(20))  # zelle | cash | check | other
    note: Mapped[Optional[str]] = mapped_column(Text)
    # one entry per part when a line is paid in pieces
    receipts: Mapped[Optional[Any]] = mapped_column(JSON)
    created_at: Mapped[Optional[datetime]] = mapped_column(
        TIMESTAMP, server_default=text("CURRENT_TIMESTAMP")
    )

    booking: Mapped["Booking"] = relationship(back_populates="payments")


class BookingReminder(Base):
    """A reminder email to a booking's client; sent_at is empty while it's going out."""

    __tablename__ = "booking_reminders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))  # sign | event | payment | picks
    # names the occasion, like "sign-3:2026-12-24"
    key: Mapped[str] = mapped_column(String(60))
    claimed_at: Mapped[datetime] = mapped_column(TIMESTAMP)
    sent_at: Mapped[Optional[datetime]] = mapped_column(TIMESTAMP)

    __table_args__ = (UniqueConstraint("booking_id", "key", name="uq_booking_reminder"),)


class CalendarFeed(Base):
    """The secret link to a photographer's shoots, or to everyone's ("all")."""

    __tablename__ = "calendar_feeds"

    key: Mapped[str] = mapped_column(String(20), primary_key=True)
    token: Mapped[str] = mapped_column(String(64), unique=True)
