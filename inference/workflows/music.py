"""Music3 workflow preparation. Only five caller fields are replaced."""

from __future__ import annotations

import copy
import json
import math
import re
from pathlib import Path

# Taken from the running MiniMaxMusic3TextEncode node. This service does not import ComfyUI.
MUSIC_FPS = 25
MUSIC_MAX_AUDIO_FRAMES = 9000
MUSIC_MIN_DURATION = 0.04
MUSIC_DEFAULT_DURATION = 120.0
MUSIC_MAX_DURATION = MUSIC_MAX_AUDIO_FRAMES / MUSIC_FPS
CLIP_DURATION_SECONDS = (15, 30, 60)
FULL_SONG_MIN_SECONDS = 180
FULL_SONG_MAX_SECONDS = 300
SEED_MIN = 0
SEED_MAX = 0xFFFFFFFFFFFFFFFF

# The verified example file contains max_duration 60. The accepted range is 0.04 to 360.
BASELINE = {
    "unet": "minimax_music3_dit_int8_convrot.safetensors",
    "clip": "minimax_music3_text_encoder_pruned_int8_convrot.safetensors",
    "vae": "minimax_music3_dav.safetensors",
    "cfg_scale": 1.7,
    "top_k": 50,
    "steps": 30,
    "cfg": 1.7,
    "sampler_name": "euler",
    "scheduler": "simple",
    "denoise": 1,
    "tile_size": 1536,
    "overlap": 64,
    "format": "mp3",
    "quality": "V0",
    "batch_size": 1,
}

EXPECTED_NODES = {
    "35": "SaveAudioAdvanced",
    "37:3": "CLIPLoader",
    "37:6": "UNETLoader",
    "37:7": "VAELoader",
    "37:9": "KSampler",
    "37:10": "ConditioningZeroOut",
    "37:12": "VAEDecodeAudio",
    "37:13": "MiniMaxMusic3TextEncode",
    "37:15": "EmptyMiniMaxMusic3LatentAudio",
    "37:38": "SeedNode",
    "37:42": "VAEDecodeAudioTiled",
    "37:43": "ComfySwitchNode",
}

MUTABLE_FIELDS = (
    ("37:13", "caption"),
    ("37:13", "lyrics"),
    ("37:13", "max_duration"),
    ("37:38", "seed"),
    ("35", "filename_prefix"),
)


def _link(value, node_id: str, index: int) -> bool:
    return value == [node_id, index]


def normalize_duration(value) -> float:
    """Return one finite float. The 0.04 UI step is not an extra multiple constraint."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("max_duration 必须是 0.04 到 360 之间的有限数值")
    try:
        number = float(value)
    except OverflowError as exc:
        raise ValueError("max_duration 必须是 0.04 到 360 之间的有限数值") from exc
    if not math.isfinite(number):
        raise ValueError("max_duration 必须是 0.04 到 360 之间的有限数值")
    below = number < MUSIC_MIN_DURATION and not math.isclose(number, MUSIC_MIN_DURATION, rel_tol=0.0, abs_tol=1e-9)
    above = number > MUSIC_MAX_DURATION and not math.isclose(number, MUSIC_MAX_DURATION, rel_tol=0.0, abs_tol=1e-9)
    if below or above:
        raise ValueError("max_duration 必须是 0.04 到 360 之间的有限数值")
    return number


def resolve_requested_duration(mode, target) -> float:
    """Map a duration mode and integer target onto ComfyUI max_duration. Do not clamp full songs to 300."""
    if not isinstance(mode, str) or mode not in {"clip", "full_song"}:
        raise ValueError("duration_mode 只能是 clip 或 full_song")
    if isinstance(target, bool) or not isinstance(target, int):
        raise ValueError("target_duration_seconds 必须是整数秒")
    if mode == "clip" and target not in CLIP_DURATION_SECONDS:
        raise ValueError("clip 的 target_duration_seconds 只能是 15、30 或 60")
    if mode == "full_song" and not FULL_SONG_MIN_SECONDS <= target <= FULL_SONG_MAX_SECONDS:
        raise ValueError("full_song 的 target_duration_seconds 必须是 180 到 300 之间的整数秒")
    return float(target)


def classify_legacy_duration(max_duration: float) -> tuple[str | None, int | None]:
    """Label an old max_duration only when it is exactly a clip or an integer full-song second."""
    number = float(max_duration)
    for seconds in CLIP_DURATION_SECONDS:
        if math.isclose(number, float(seconds), rel_tol=0.0, abs_tol=1e-9):
            return "clip", seconds
    whole = round(number)
    if FULL_SONG_MIN_SECONDS <= whole <= FULL_SONG_MAX_SECONDS and math.isclose(
        number, float(whole), rel_tol=0.0, abs_tol=1e-9
    ):
        return "full_song", whole
    return None, None


def normalize_seed(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < SEED_MIN or value > SEED_MAX:
        raise ValueError("seed 必须是 0 到 18446744073709551615 之间的整数")
    return value


def bounded_audio_frames(max_duration) -> int:
    """Mirror the node: min(9000, max(1, round(duration * 25))). Do not send this instead of max_duration."""
    number = normalize_duration(max_duration)
    return min(MUSIC_MAX_AUDIO_FRAMES, max(1, round(number * MUSIC_FPS)))


def _number(value, expected: float) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return float(value) == float(expected)


def validate_music_workflow(data) -> None:
    if not isinstance(data, dict) or set(data) != set(EXPECTED_NODES):
        raise ValueError("音乐工作流节点与已验证基线不一致")
    for node_id, class_type in EXPECTED_NODES.items():
        node = data.get(node_id)
        if not isinstance(node, dict) or node.get("class_type") != class_type or not isinstance(node.get("inputs"), dict):
            raise ValueError("音乐工作流节点与已验证基线不一致")

    text = data["37:13"]["inputs"]
    seed = data["37:38"]["inputs"]
    sampler = data["37:9"]["inputs"]
    tiled = data["37:42"]["inputs"]
    switch = data["37:43"]["inputs"]
    save = data["35"]["inputs"]
    latent = data["37:15"]["inputs"]

    if data["37:6"]["inputs"].get("unet_name") != BASELINE["unet"]:
        raise ValueError("音乐工作流 DiT 与已验证基线不一致")
    if data["37:3"]["inputs"].get("clip_name") != BASELINE["clip"]:
        raise ValueError("音乐工作流文本编码器与已验证基线不一致")
    if data["37:7"]["inputs"].get("vae_name") != BASELINE["vae"]:
        raise ValueError("音乐工作流 VAE 与已验证基线不一致")
    if not _link(text.get("clip"), "37:3", 0) or not _link(text.get("seed"), "37:38", 0):
        raise ValueError("音乐工作流文本编码连线与已验证基线不一致")
    if not _number(text.get("cfg_scale"), BASELINE["cfg_scale"]) or text.get("top_k") != BASELINE["top_k"]:
        raise ValueError("音乐工作流文本编码参数与已验证基线不一致")
    if not isinstance(text.get("caption"), str) or not isinstance(text.get("lyrics"), str):
        raise ValueError("音乐工作流 caption 或 lyrics 无效")
    try:
        normalize_duration(text.get("max_duration"))
    except ValueError as exc:
        raise ValueError("音乐工作流 max_duration 无效") from exc
    try:
        normalize_seed(seed.get("seed"))
    except ValueError as exc:
        raise ValueError("音乐工作流 seed 无效") from exc
    if (
        not _link(sampler.get("seed"), "37:38", 0)
        or not _link(sampler.get("model"), "37:6", 0)
        or not _link(sampler.get("positive"), "37:13", 0)
        or not _link(sampler.get("negative"), "37:10", 0)
        or not _link(sampler.get("latent_image"), "37:15", 0)
    ):
        raise ValueError("音乐工作流采样器连线与已验证基线不一致")
    if sampler.get("steps") != BASELINE["steps"] or not _number(sampler.get("cfg"), BASELINE["cfg"]):
        raise ValueError("音乐工作流采样步数或 CFG 与已验证基线不一致")
    if (
        sampler.get("sampler_name") != BASELINE["sampler_name"]
        or sampler.get("scheduler") != BASELINE["scheduler"]
        or not _number(sampler.get("denoise"), BASELINE["denoise"])
    ):
        raise ValueError("音乐工作流采样器与已验证基线不一致")
    if (
        tiled.get("tile_size") != BASELINE["tile_size"]
        or tiled.get("overlap") != BASELINE["overlap"]
        or not _link(tiled.get("samples"), "37:9", 0)
        or not _link(tiled.get("vae"), "37:7", 0)
    ):
        raise ValueError("音乐工作流分块解码参数与已验证基线不一致")
    if (
        switch.get("switch") is not True
        or not _link(switch.get("on_true"), "37:42", 0)
        or not _link(switch.get("on_false"), "37:12", 0)
    ):
        raise ValueError("音乐工作流解码开关与已验证基线不一致")
    if not _link(latent.get("seconds"), "37:13", 1) or latent.get("batch_size") != BASELINE["batch_size"]:
        raise ValueError("音乐工作流时长连线与已验证基线不一致")
    if (
        not _link(save.get("audio"), "37:43", 0)
        or save.get("format") != BASELINE["format"]
        or save.get("format.quality") != BASELINE["quality"]
        or not isinstance(save.get("filename_prefix"), str)
    ):
        raise ValueError("音乐工作流输出格式与已验证基线不一致")


def load_music_workflow(path: Path) -> dict:
    if not path.is_file():
        raise FileNotFoundError(str(path))
    data = json.loads(path.read_bytes())
    validate_music_workflow(data)
    return data


def prepare_music_workflow(
    path: Path,
    caption: str,
    lyrics: str,
    max_duration: int | float,
    seed: int,
    task_id: str,
) -> dict:
    if not isinstance(task_id, str) or not re.fullmatch(r"[0-9a-f]{32}", task_id):
        raise ValueError("任务编号无效")
    if not isinstance(caption, str) or not caption.strip():
        raise ValueError("caption 无效")
    if not isinstance(lyrics, str):
        raise ValueError("lyrics 无效")
    duration = normalize_duration(max_duration)
    seed_value = normalize_seed(seed)
    workflow = copy.deepcopy(load_music_workflow(path))
    workflow["37:13"]["inputs"]["caption"] = caption
    workflow["37:13"]["inputs"]["lyrics"] = lyrics
    workflow["37:13"]["inputs"]["max_duration"] = duration
    workflow["37:38"]["inputs"]["seed"] = seed_value
    workflow["35"]["inputs"]["filename_prefix"] = f"audio/inference_{task_id}"
    validate_music_workflow(workflow)
    return workflow
