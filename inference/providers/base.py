"""Provider contract shared by image, video, and audio engines."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class TaskInput:
    task_id: str
    media_type: str
    mode: str
    prompt: str
    params: dict
    first_image: bytes | None = None
    last_image: bytes | None = None
    first_filename: str | None = None
    last_filename: str | None = None


@dataclass
class ProviderSubmission:
    provider_task_id: str
    provider_status: str | None = None


@dataclass
class ProviderTaskStatus:
    provider_status: str
    normalized: str
    error_code: str | None = None
    error_message: str | None = None


@dataclass
class ProviderAsset:
    media_type: str
    mime_type: str
    data: bytes
    filename: str


class Provider:
    provider_id = "provider"
    supported_media_types: tuple[str, ...] = ()
    supported_modes: tuple[str, ...] = ()

    def health(self) -> dict:
        raise NotImplementedError

    def submit(self, task: TaskInput) -> ProviderSubmission:
        raise NotImplementedError

    def poll(self, provider_task_id: str) -> ProviderTaskStatus:
        raise NotImplementedError

    def fetch_assets(self, provider_task_id: str, task: TaskInput) -> list[ProviderAsset]:
        raise NotImplementedError
