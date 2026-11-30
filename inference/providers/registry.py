"""Provider registry. Image, video, and music each keep their own ComfyUI client."""

from __future__ import annotations

from inference.config import Settings
from inference.providers.comfyui.client import RequestsTransport, Transport
from inference.providers.comfyui.image import ComfyUIH3ImageProvider
from inference.providers.comfyui.music import ComfyUIMusic3Provider
from inference.providers.comfyui.video import ComfyUIH3VideoProvider


class Registry:
    def __init__(
        self,
        settings: Settings,
        image_transport: Transport | None = None,
        video_transport: Transport | None = None,
        music_transport: Transport | None = None,
    ):
        self.image = ComfyUIH3ImageProvider(settings, image_transport or RequestsTransport())
        self.video = ComfyUIH3VideoProvider(settings, video_transport or RequestsTransport())
        self.music = ComfyUIMusic3Provider(settings, music_transport or RequestsTransport())

    def for_media(self, media_type: str):
        if media_type == "image":
            return self.image
        if media_type == "video":
            return self.video
        if media_type == "audio":
            return self.music
        raise KeyError(media_type)
