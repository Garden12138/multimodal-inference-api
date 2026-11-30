"""Liveness and authenticated provider health."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request

router = APIRouter()
logger = logging.getLogger("inference.health")


@router.get("/healthz")
def healthz():
    return {"status": "ok"}


@router.get("/v1/health")
def health(request: Request):
    registry = request.app.state.registry
    image = registry.image.health()
    video = registry.video.health()
    try:
        music = registry.music.health()
    except Exception:
        logger.info("music health check failed")
        music = {
            "provider": getattr(registry.music, "provider_id", "comfyui_minimax_music3"),
            "status": "degraded",
            "reachable": False,
            "workflows": {},
        }
    # Image and video keep the previous aggregate. A music outage stays on providers.music.
    statuses = {image.get("status"), video.get("status")}
    if statuses == {"ok"}:
        overall = "ok"
    elif "ok" in statuses or "degraded" in statuses:
        overall = "degraded"
    else:
        overall = "unreachable"
    return {
        "service": "multimodal-inference-api",
        "status": overall,
        "providers": {"image": image, "video": video, "music": music},
    }
