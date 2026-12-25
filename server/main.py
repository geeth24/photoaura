from fastapi import FastAPI, Depends, HTTPException, status
import asyncio
from contextlib import asynccontextmanager
import logging
from starlette.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func
import os

from config import settings
from db.base import get_session, warm_up
from db.models import Album, User, FileMetadata
from sqlalchemy.orm import Session
from dependencies import oauth2_scheme, verify_token
from utils.gzip_json import JsonGZipMiddleware
from routers.auth.auth_router import router as auth_router
from routers.user.user import router as user_router
from routers.album.album_routes import router as album_router
from routers.album.smart_router import router as smart_router
from routers.files.files_router import router as files_router
from routers.category.category import router as category_router
from routers.face.face_router import router as face_router
from routers.websocket.websocket_router import router as websocket_router
from routers.video.video_router import router as video_router
from routers.client_files.client_files_router import router as client_files_router
from routers.admin.ops_router import router as ops_router
from routers.admin.preview_router import router as preview_router
from routers.revisions.revisions_router import router as revisions_router
from routers.app_config.app_config_router import router as app_config_router
from routers.places.places_router import router as places_router
from routers.bookings.bookings_router import router as bookings_router
from routers.bookings.calendar_router import router as calendar_router
from routers.reels.reels_router import router as reels_router
from services import reminder_jobs


@asynccontextmanager
async def lifespan(app: FastAPI):
    print("🚀 PhotoAura API starting up...")
    try:
        warm_up()
    except Exception as e:
        logging.warning("warm-up skipped: %s", e)
    reminding = asyncio.create_task(reminder_jobs.loop())
    yield
    reminding.cancel()
    print("👋 PhotoAura API shutting down...")


app = FastAPI(lifespan=lifespan)

app.add_middleware(JsonGZipMiddleware, minimum_size=1000, compresslevel=5)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS if settings.CORS_ORIGINS != ["*"] else ["*"],
    allow_credentials=True,
    expose_headers=["*"],
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

app.include_router(user_router)
app.include_router(auth_router)
app.include_router(album_router)
app.include_router(smart_router)
app.include_router(files_router)
app.include_router(websocket_router)
app.include_router(category_router)
app.include_router(face_router)
app.include_router(video_router)
app.include_router(client_files_router)
app.include_router(ops_router)
app.include_router(preview_router)
app.include_router(revisions_router)
app.include_router(app_config_router)
app.include_router(places_router)
app.include_router(bookings_router)
app.include_router(calendar_router)
app.include_router(reels_router)
os.makedirs(settings.DATA_DIR, exist_ok=True)
app.mount("/api/static", StaticFiles(directory=settings.DATA_DIR), name="static")


@app.get("/")
async def root():
    return {"message": "PhotoAura API Root"}


@app.get("/api")
async def api_root():
    return {"message": "PhotoAura API"}


@app.get("/api/dashboard/")
def get_dashboard(
    token: str = Depends(oauth2_scheme), session: Session = Depends(get_session)
):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    verify_token(token, credentials_exception)

    albums_count, users_count, photos_count = session.query(
        session.query(func.count(Album.id)).scalar_subquery(),
        session.query(func.count(User.id)).scalar_subquery(),
        session.query(func.count(FileMetadata.id)).scalar_subquery(),
    ).one()

    return {
        "albums": albums_count,
        "users": users_count,
        "photos": photos_count,
    }
