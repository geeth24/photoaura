"""Face embedding service — runs on the GPU box, shared with other GPU work.

Fetches a photo from S3 and hands it to the models in pipeline.py, which only
hold GPU memory while photos are coming in (see engine.py)."""

import os
from contextlib import asynccontextmanager

import boto3
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from engine import BadImage, Engine

_engine = Engine(idle_seconds=float(os.environ.get("FACE_IDLE_SECONDS", "300")))

_s3 = boto3.client(
    "s3",
    aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID"),
    aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY"),
    region_name=os.environ.get("AWS_REGION", "us-east-1"),
)


@asynccontextmanager
async def _lifespan(_app):
    _engine.start()
    yield
    # uvicorn dies by signal, which skips the exit hooks that would end the worker
    _engine.stop()


app = FastAPI(title="photoaura-faces", lifespan=_lifespan)


class EmbedRequest(BaseModel):
    bucket: str
    key: str


@app.get("/health")
def health():
    loaded = _engine.loaded
    return {
        "ok": True,
        "model": os.environ.get("FACE_MODEL", "buffalo_l"),
        "loaded": loaded is not None,
        "device": loaded["device"] if loaded else None,
        "idle_seconds": _engine.idle_seconds,
    }


@app.post("/embed")
def embed(req: EmbedRequest):
    try:
        data = _s3.get_object(Bucket=req.bucket, Key=req.key)["Body"].read()
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"s3 fetch failed: {e}")
    try:
        return _engine.analyze(data)
    except BadImage as e:
        raise HTTPException(status_code=400, detail=f"image decode failed: {e}")
