"""MiniMax Music3 provider. ComfyUI is called on the configured music port."""

from __future__ import annotations

import logging
from pathlib import Path

from inference.config import Settings
from inference.errors import ProviderError
from inference.providers.base import Provider, ProviderAsset, ProviderSubmission, ProviderTaskStatus, TaskInput
from inference.providers.comfyui.client import ComfyUIClient, Transport, safe_filename, safe_subfolder
from inference.workflows.music import load_music_workflow, prepare_music_workflow

logger = logging.getLogger("inference.music")
MUSIC_MODEL = "MiniMax-Music3"
OUTPUT_NODE = "35"


def looks_like_mp3(data: bytes) -> bool:
    if not isinstance(data, (bytes, bytearray)) or len(data) < 4:
        return False
    if data.startswith(b"ID3") and len(data) > 10:
        return True
    return data[0] == 0xFF and (data[1] & 0xE0) == 0xE0


def extract_audio(record: dict) -> list[dict]:
    outputs = record.get("outputs") if isinstance(record, dict) else None
    if not isinstance(outputs, dict):
        return []
    node_output = outputs.get(OUTPUT_NODE)
    if not isinstance(node_output, dict):
        return []
    items = node_output.get("audio")
    if not isinstance(items, list):
        return []
    found = []
    for item in items:
        if not isinstance(item, dict):
            continue
        filename = item.get("filename")
        subfolder = item.get("subfolder") or ""
        file_type = item.get("type") or "output"
        if not isinstance(filename, str) or Path(filename).suffix.lower() != ".mp3":
            continue
        if not safe_filename(filename) or not isinstance(subfolder, str) or not safe_subfolder(subfolder):
            continue
        if file_type not in {"output", "temp"}:
            continue
        found.append({"filename": filename, "subfolder": subfolder, "type": file_type})
    return found


def interpret_music_history(provider_task_id: str, body: dict) -> tuple[ProviderTaskStatus, dict | None]:
    if not isinstance(body, dict) or provider_task_id not in body:
        return ProviderTaskStatus("pending", "running"), None
    record = body.get(provider_task_id)
    if not isinstance(record, dict):
        return ProviderTaskStatus("pending", "running"), None
    status = record.get("status") if isinstance(record.get("status"), dict) else {}
    status_str = status.get("status_str")
    if not isinstance(status_str, str) or not status_str:
        return ProviderTaskStatus("pending", "running"), record
    if status_str == "success":
        if not extract_audio(record):
            return (
                ProviderTaskStatus("success", "failed", "RESULT_NOT_FOUND", "音乐任务已结束，但没有输出文件。"),
                record,
            )
        return ProviderTaskStatus("success", "succeeded"), record
    if status_str == "error":
        return ProviderTaskStatus("error", "failed", "PROVIDER_REJECTED", "音乐生成失败。"), record
    if status.get("completed") is True:
        return (
            ProviderTaskStatus(status_str, "failed", "PROVIDER_REJECTED", "音乐服务返回了无法识别的完成状态。"),
            record,
        )
    return ProviderTaskStatus(status_str, "running"), record


class ComfyUIMusic3Provider(Provider):
    provider_id = "comfyui_minimax_music3"
    supported_media_types = ("audio",)
    supported_modes = ("t2m",)
    model = MUSIC_MODEL

    def __init__(self, settings: Settings, transport: Transport):
        self.settings = settings
        self.client = ComfyUIClient(settings.music_comfy_base_url, transport)

    def workflow_flags(self) -> dict[str, bool]:
        try:
            load_music_workflow(self.settings.music_workflow)
            return {"t2m": True}
        except Exception:
            logger.info("music workflow not ready")
            return {"t2m": False}

    def health(self) -> dict:
        workflows = self.workflow_flags()
        response = self.client.system_stats()
        if response is None:
            return {"provider": self.provider_id, "status": "unreachable", "reachable": False, "workflows": workflows}
        if response.status_code != 200:
            return {"provider": self.provider_id, "status": "degraded", "reachable": False, "workflows": workflows}
        status = "ok" if all(workflows.values()) else "degraded"
        return {"provider": self.provider_id, "status": status, "reachable": True, "workflows": workflows}

    def submit(self, task: TaskInput) -> ProviderSubmission:
        params = task.params or {}
        try:
            workflow = prepare_music_workflow(
                self.settings.music_workflow,
                task.prompt,
                params.get("lyrics", ""),
                params.get("max_duration"),
                params.get("seed"),
                task.task_id,
            )
        except FileNotFoundError as exc:
            raise ProviderError("WORKFLOW_NOT_READY", "音乐生成工作流尚未配置。", 503) from exc
        except (ValueError, TypeError) as exc:
            logger.info("music workflow invalid")
            raise ProviderError("WORKFLOW_INVALID", "音乐生成工作流无效，已停止提交。", 503) from exc
        prompt_id = self.client.submit_prompt(workflow, task.task_id, self.settings.music_request_timeout)
        return ProviderSubmission(prompt_id, "queued")

    def poll(self, provider_task_id: str) -> ProviderTaskStatus:
        status, _record = self._history(provider_task_id)
        return status

    def fetch_assets(self, provider_task_id: str, task: TaskInput) -> list[ProviderAsset]:
        status, record = self._history(provider_task_id)
        if status.normalized != "succeeded" or record is None:
            raise ProviderError(
                status.error_code or "RESULT_NOT_FOUND",
                status.error_message or "音乐结果还不存在。",
                502,
            )
        clips = extract_audio(record)
        if not clips:
            raise ProviderError("RESULT_NOT_FOUND", "音乐任务已结束，但没有输出文件。", 502)
        assets = []
        for index, clip in enumerate(clips, start=1):
            response = self.client.view(
                clip["filename"],
                clip["subfolder"],
                clip["type"],
                self.settings.music_request_timeout,
            )
            if response.status_code >= 400 or not response.content:
                raise ProviderError("RESULT_NOT_FOUND", "音乐结果无法下载。", 502)
            if len(response.content) > self.settings.max_output_audio_bytes:
                raise ProviderError("OUTPUT_TOO_LARGE", "音乐结果超过大小上限，未自动重新下载。", 500)
            if not looks_like_mp3(response.content):
                raise ProviderError("RESULT_INVALID", "音乐服务返回的内容不是有效 MP3。", 502)
            filename = f"{task.task_id}.mp3" if len(clips) == 1 else f"{task.task_id}_{index}.mp3"
            assets.append(ProviderAsset("audio", "audio/mpeg", response.content, filename))
        return assets

    def _history(self, provider_task_id: str) -> tuple[ProviderTaskStatus, dict | None]:
        response = self.client.history(provider_task_id, self.settings.music_request_timeout)
        if response.status_code == 404:
            return ProviderTaskStatus("pending", "running"), None
        if response.status_code >= 400:
            raise ProviderError("PROVIDER_UNAVAILABLE", "查询音乐任务失败。", 503)
        try:
            body = response.json()
        except (ValueError, UnicodeError) as exc:
            raise ProviderError("PROVIDER_REJECTED", "音乐任务状态无法解析。", 502) from exc
        return interpret_music_history(provider_task_id, body)
