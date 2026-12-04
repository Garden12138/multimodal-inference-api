"""Asynchronous MiniMax Music3 generation API."""

from __future__ import annotations

import math
import re
import secrets

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from inference.api.responses import read_json_object
from inference.assets.signing import signed_asset_path
from inference.config import Settings
from inference.db.repository import create_task, get_task, list_assets
from inference.errors import InferenceError, ProtocolError
from inference.providers.comfyui.music import MUSIC_MODEL
from inference.workflows.music import (
    classify_legacy_duration,
    normalize_duration,
    normalize_seed,
    resolve_requested_duration,
)

router = APIRouter(prefix="/v1")
HEX_ID = re.compile(r"^[0-9a-f]{32}$")


@router.post("/music/generations", status_code=202)
async def create_music(request: Request):
    settings: Settings = request.app.state.settings
    if "application/json" not in request.headers.get("content-type", "").lower():
        raise InferenceError("UNSUPPORTED_MEDIA", "Content-Type 必须是 application/json。", 415)
    try:
        body = await read_json_object(request, settings.max_body_bytes, parse_nonfinite=True)
    except ProtocolError as exc:
        code = "BODY_TOO_LARGE" if exc.http_status == 413 else "BAD_JSON"
        message = "请求体过大。" if exc.http_status == 413 else "请求 JSON 无法解析。"
        raise InferenceError(code, message, exc.http_status) from exc
    caption, lyrics, max_duration, seed, duration_mode, target_duration_seconds = _parse_music_request(body)
    task = create_task(
        settings,
        media_type="audio",
        model=MUSIC_MODEL,
        mode="t2m",
        prompt=caption,
        params={
            "caption": caption,
            "lyrics": lyrics,
            "max_duration": max_duration,
            "seed": seed,
            "duration_mode": duration_mode,
            "target_duration_seconds": target_duration_seconds,
        },
        provider="comfyui_minimax_music3",
    )
    return {
        "task_id": task.id,
        "model": MUSIC_MODEL,
        "status": task.status,
        "max_duration": max_duration,
        "seed": seed,
        "duration_mode": duration_mode,
        "target_duration_seconds": target_duration_seconds,
    }


@router.get("/music/generations/{task_id}")
def get_music(task_id: str, request: Request):
    if not HEX_ID.fullmatch(task_id):
        raise InferenceError("NOT_FOUND", "任务不存在。", 404)
    settings: Settings = request.app.state.settings
    task = get_task(settings, task_id)
    if task is None or task.media_type != "audio":
        raise InferenceError("NOT_FOUND", "任务不存在。", 404)
    assets = []
    if task.status == "succeeded":
        for asset in list_assets(settings, task.id):
            assets.append(
                {
                    "asset_id": asset.id,
                    "filename": asset.filename,
                    "mime_type": asset.mime_type,
                    "url": signed_asset_path(settings, asset.id),
                    "sha256": asset.sha256,
                    "size_bytes": asset.size_bytes,
                }
            )
    payload = {
        "task_id": task.id,
        "model": task.model,
        "status": task.status,
        "max_duration": task.params.get("max_duration"),
        "seed": task.params.get("seed"),
        "duration_mode": task.params.get("duration_mode"),
        "target_duration_seconds": task.params.get("target_duration_seconds"),
        "actual_duration_seconds": task.params.get("actual_duration_seconds"),
        "assets": assets,
    }
    if task.status in {"failed", "needs_review"}:
        payload["error"] = {"code": task.error_code, "message": task.error_message}
    if task.status == "needs_review":
        payload["attention_required"] = True
    return JSONResponse(payload)


def _parse_music_request(body: dict) -> tuple[str, str, float, int, str | None, int | None]:
    unknown = set(body) - {
        "model",
        "caption",
        "lyrics",
        "max_duration",
        "seed",
        "duration_mode",
        "target_duration_seconds",
    }
    if unknown:
        raise InferenceError("INPUT_INVALID", "请求包含不支持的字段。", 422)
    if body.get("model") != MUSIC_MODEL:
        raise InferenceError("INPUT_INVALID", "音乐模型仅支持 MiniMax-Music3。", 422)
    caption = body.get("caption")
    if not isinstance(caption, str) or not caption.strip():
        raise InferenceError("INPUT_INVALID", "caption 不能为空。", 422)
    if "lyrics" in body:
        lyrics = body.get("lyrics")
        if not isinstance(lyrics, str):
            raise InferenceError("INPUT_INVALID", "lyrics 必须是字符串。", 422)
    else:
        lyrics = ""
    max_duration, duration_mode, target_duration_seconds = _resolve_duration_fields(body)
    if "seed" in body:
        try:
            seed = normalize_seed(body.get("seed"))
        except ValueError as exc:
            raise InferenceError("INPUT_INVALID", str(exc), 422) from exc
    else:
        seed = normalize_seed(secrets.randbits(63))
    return caption.strip(), lyrics, max_duration, seed, duration_mode, target_duration_seconds


def _resolve_duration_fields(body: dict) -> tuple[float, str | None, int | None]:
    has_mode = "duration_mode" in body
    has_target = "target_duration_seconds" in body
    has_max = "max_duration" in body
    if has_mode != has_target:
        raise InferenceError("INPUT_INVALID", "duration_mode 和 target_duration_seconds 必须同时提供。", 422)
    if has_mode:
        try:
            mapped = resolve_requested_duration(body.get("duration_mode"), body.get("target_duration_seconds"))
        except ValueError as exc:
            raise InferenceError("INPUT_INVALID", str(exc), 422) from exc
        if has_max:
            try:
                legacy = normalize_duration(body.get("max_duration"))
            except ValueError as exc:
                raise InferenceError("INPUT_INVALID", str(exc), 422) from exc
            if not math.isclose(legacy, mapped, rel_tol=0.0, abs_tol=1e-9):
                raise InferenceError(
                    "INPUT_INVALID",
                    "max_duration 与 duration_mode、target_duration_seconds 冲突。",
                    422,
                )
        return mapped, body.get("duration_mode"), body.get("target_duration_seconds")
    if not has_max:
        raise InferenceError("INPUT_INVALID", "max_duration 必须是 0.04 到 360 之间的有限数值。", 422)
    try:
        max_duration = normalize_duration(body.get("max_duration"))
    except ValueError as exc:
        raise InferenceError("INPUT_INVALID", str(exc), 422) from exc
    mode, target = classify_legacy_duration(max_duration)
    return max_duration, mode, target
