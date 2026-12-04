"""Music3 clip and full-song duration contract.

Target duration is a generation budget. Actual duration comes from MP3 frames.
"""

import math
import threading
import time

from inference.config import load_settings
from inference.db.repository import create_task, get_task, mark_running, update_task
from inference.jobs.scheduler import drain
from inference.jobs.worker import process_one
from inference.providers.base import ProviderTaskStatus
from tests.helpers import API_KEY, ScriptedComfy, build_stack, mp3_bytes, png_bytes, video_payload

LYRICS = "DURATION_LYRICS_MUST_NOT_APPEAR_IN_LOGS"


def _cbr_frame(xing_frames: int | None = None, *, tag: bytes = b"Xing") -> bytes:
    """MPEG1 Layer III, 128 kbps, 32000 Hz, stereo, no padding. Frame is 576 bytes."""
    frame = bytearray(576)
    frame[:4] = bytes((0xFF, 0xFB, 0x98, 0x00))
    if xing_frames is not None:
        frame[36:40] = tag
        frame[40:44] = (1).to_bytes(4, "big")
        frame[44:48] = xing_frames.to_bytes(4, "big")
    return bytes(frame)


def _vbr_frame(bitrate_byte: int, length: int) -> bytes:
    frame = bytearray(length)
    frame[:4] = bytes((0xFF, 0xFB, bitrate_byte, 0x00))
    return bytes(frame)


def _id3v2(payload: bytes) -> bytes:
    size = len(payload)
    encoded = bytes(((size >> 21) & 0x7F, (size >> 14) & 0x7F, (size >> 7) & 0x7F, size & 0x7F))
    return b"ID3\x03\x00\x00" + encoded + payload


def measured_mp3(frame_count: int = 10, *, xing_frames: int | None = None) -> bytes:
    first = _cbr_frame(xing_frames)
    rest = _cbr_frame() * (frame_count - 1)
    tag = b"ID3\x03\x00\x00\x00\x00\x00\x00"
    return tag + first + rest


def _post(stack, body):
    return stack.client.post("/v1/music/generations", headers=stack.headers, json=body)


def _body(**extra):
    body = {
        "model": "MiniMax-Music3",
        "caption": "warm piano and soft drums",
        "lyrics": LYRICS,
        "seed": 7,
    }
    body.update(extra)
    return body


def _workflow_duration(stack) -> float:
    workflow = stack.music.prompt_calls[-1]["json"]["prompt"]
    return workflow["37:13"]["inputs"]["max_duration"]


def test_mp3_duration_uses_complete_frames_and_rejects_inconsistent_xing():
    from inference.assets.mp3_duration import read_mp3_duration_seconds

    def seconds(frame_count: int) -> float:
        return frame_count * 1152 / 32000

    cbr = _cbr_frame() * 10
    assert math.isclose(read_mp3_duration_seconds(cbr), seconds(10), rel_tol=0.0, abs_tol=1e-9)
    tagged = _id3v2(b"TIT2test-title") + cbr
    original = bytearray(tagged)
    assert math.isclose(read_mp3_duration_seconds(original), seconds(10), rel_tol=0.0, abs_tol=1e-9)
    assert bytes(original) == tagged

    consistent = measured_mp3(10, xing_frames=10)
    assert math.isclose(read_mp3_duration_seconds(consistent), seconds(10), rel_tol=0.0, abs_tol=1e-9)
    info = _cbr_frame(4, tag=b"Info") + _cbr_frame() * 3
    assert math.isclose(read_mp3_duration_seconds(info), seconds(4), rel_tol=0.0, abs_tol=1e-9)

    assert read_mp3_duration_seconds(measured_mp3(1, xing_frames=25)) is None
    assert read_mp3_duration_seconds(_cbr_frame(25) + _cbr_frame()) is None

    vbr = _vbr_frame(0x98, 576) + _vbr_frame(0xA8, 720) + _vbr_frame(0x98, 576)
    assert math.isclose(read_mp3_duration_seconds(vbr), seconds(3), rel_tol=0.0, abs_tol=1e-9)

    incomplete = bytes((0xFF, 0xFB, 0x98, 0x00)) + b"\x00" * 32
    assert read_mp3_duration_seconds(incomplete) is None
    assert read_mp3_duration_seconds(_id3v2(b"tag") + incomplete) is None
    assert read_mp3_duration_seconds(mp3_bytes()) is None
    assert read_mp3_duration_seconds(b"") is None
    assert read_mp3_duration_seconds(b"ID3\x03\x00\x00\x00\x00\x00\x00not-audio") is None


def test_clip_and_full_song_map_target_to_max_duration(tmp_path):
    stack = build_stack(tmp_path, music=ScriptedComfy(audio=measured_mp3()))
    try:
        cases = (
            ("clip", 15, 15.0),
            ("clip", 30, 30.0),
            ("clip", 60, 60.0),
            ("full_song", 180, 180.0),
            ("full_song", 210, 210.0),
            ("full_song", 240, 240.0),
            ("full_song", 255, 255.0),
            ("full_song", 300, 300.0),
        )
        for mode, target, mapped in cases:
            before = len(stack.music.prompt_calls)
            created = _post(stack, _body(duration_mode=mode, target_duration_seconds=target))
            assert created.status_code == 202, created.text
            payload = created.json()
            assert payload["status"] == "queued"
            assert payload["duration_mode"] == mode
            assert payload["target_duration_seconds"] == target
            assert isinstance(payload["target_duration_seconds"], int)
            assert isinstance(payload["max_duration"], float)
            assert payload["max_duration"] == mapped
            assert len(stack.music.prompt_calls) == before
            task = get_task(stack.settings, payload["task_id"])
            assert task.params["duration_mode"] == mode
            assert task.params["target_duration_seconds"] == target
            assert task.params["max_duration"] == mapped
            assert "actual_duration_seconds" not in task.params
            drain_count = drain(stack.settings, stack.registry)
            assert drain_count == 1
            assert len(stack.music.prompt_calls) == before + 1
            node_duration = _workflow_duration(stack)
            assert isinstance(node_duration, float)
            assert node_duration == mapped
            detail = stack.client.get(f"/v1/music/generations/{payload['task_id']}", headers=stack.headers)
            assert detail.status_code == 200
            body = detail.json()
            assert body["status"] == "succeeded"
            assert body["duration_mode"] == mode
            assert body["target_duration_seconds"] == target
            assert body["max_duration"] == mapped
            assert math.isclose(body["actual_duration_seconds"], 10 * 1152 / 32000, rel_tol=0.0, abs_tol=1e-9)
            assert body["actual_duration_seconds"] != target
            assert body["assets"][0]["mime_type"] == "audio/mpeg"
            downloaded = stack.client.get(body["assets"][0]["url"])
            assert downloaded.status_code == 200
            assert downloaded.content == measured_mp3()
    finally:
        stack.client.__exit__(None, None, None)


def test_duration_modes_reject_out_of_range_and_partial_fields(tmp_path):
    stack = build_stack(tmp_path)
    try:
        rejected = [
            {"duration_mode": "full_song", "target_duration_seconds": 179},
            {"duration_mode": "full_song", "target_duration_seconds": 301},
            {"duration_mode": "full_song", "target_duration_seconds": 180.0},
            {"duration_mode": "full_song", "target_duration_seconds": True},
            {"duration_mode": "full_song", "target_duration_seconds": "240"},
            {"duration_mode": "clip", "target_duration_seconds": 45},
            {"duration_mode": "clip", "target_duration_seconds": 180},
            {"duration_mode": "clip", "target_duration_seconds": 90},
            {"duration_mode": "song", "target_duration_seconds": 240},
            {"duration_mode": "clip"},
            {"target_duration_seconds": 30},
            {"duration_mode": "clip", "max_duration": 60},
            {},
        ]
        for extra in rejected:
            response = _post(stack, _body(**extra))
            assert response.status_code == 422, extra
            assert response.json()["error"]["code"] == "INPUT_INVALID"
        partial = _post(stack, _body(duration_mode="full_song"))
        assert "同时提供" in partial.json()["error"]["message"]
        only_target = _post(stack, _body(target_duration_seconds=240))
        assert "同时提供" in only_target.json()["error"]["message"]
        too_short = _post(stack, _body(duration_mode="full_song", target_duration_seconds=179))
        assert "180" in too_short.json()["error"]["message"]
        too_long = _post(stack, _body(duration_mode="full_song", target_duration_seconds=301))
        assert "300" in too_long.json()["error"]["message"]
        omitted = _post(stack, _body())
        assert "max_duration" in omitted.json()["error"]["message"]
        assert stack.music.prompt_calls == []
    finally:
        stack.client.__exit__(None, None, None)


def test_legacy_max_duration_stays_compatible_and_conflicts_return_422(tmp_path):
    stack = build_stack(tmp_path, music=ScriptedComfy(audio=measured_mp3()))
    try:
        legacy_cases = (
            (15, "clip", 15),
            (30, "clip", 30),
            (60, "clip", 60),
            (240, "full_song", 240),
            (90, None, None),
            (15.04, None, None),
            (360, None, None),
            (0.04, None, None),
        )
        for max_duration, mode, target in legacy_cases:
            created = _post(stack, _body(max_duration=max_duration))
            assert created.status_code == 202, (max_duration, created.text)
            payload = created.json()
            assert isinstance(payload["max_duration"], float)
            assert math.isclose(payload["max_duration"], float(max_duration), rel_tol=0.0, abs_tol=1e-9)
            assert payload["duration_mode"] == mode
            assert payload["target_duration_seconds"] == target
            drain(stack.settings, stack.registry)
            node_duration = _workflow_duration(stack)
            assert isinstance(node_duration, float)
            assert math.isclose(node_duration, float(max_duration), rel_tol=0.0, abs_tol=1e-9)

        agreed = _post(
            stack,
            _body(duration_mode="full_song", target_duration_seconds=240, max_duration=240),
        )
        assert agreed.status_code == 202, agreed.text
        assert agreed.json()["max_duration"] == 240.0
        assert agreed.json()["duration_mode"] == "full_song"
        assert agreed.json()["target_duration_seconds"] == 240
        clip_agreed = _post(
            stack,
            _body(duration_mode="clip", target_duration_seconds=30, max_duration=30.0),
        )
        assert clip_agreed.status_code == 202, clip_agreed.text
        assert clip_agreed.json()["max_duration"] == 30.0

        conflict = _post(
            stack,
            _body(duration_mode="clip", target_duration_seconds=30, max_duration=60),
        )
        assert conflict.status_code == 422
        assert conflict.json()["error"]["code"] == "INPUT_INVALID"
        assert "冲突" in conflict.json()["error"]["message"]
        song_conflict = _post(
            stack,
            _body(duration_mode="full_song", target_duration_seconds=240, max_duration=300),
        )
        assert song_conflict.status_code == 422
        assert "冲突" in song_conflict.json()["error"]["message"]
        unknown = _post(stack, _body(max_duration=60, style="pop"))
        assert unknown.status_code == 422
    finally:
        stack.client.__exit__(None, None, None)


def test_old_task_rows_without_duration_metadata_still_read(tmp_path):
    stack = build_stack(tmp_path)
    try:
        task = create_task(
            stack.settings,
            media_type="audio",
            model="MiniMax-Music3",
            mode="t2m",
            prompt="known",
            params={"caption": "known", "lyrics": "", "max_duration": 60, "seed": 3},
            provider="comfyui_minimax_music3",
        )
        detail = stack.client.get(f"/v1/music/generations/{task.id}", headers=stack.headers)
        assert detail.status_code == 200, detail.text
        body = detail.json()
        assert body["status"] == "queued"
        assert body["max_duration"] == 60
        assert body["seed"] == 3
        assert body["duration_mode"] is None
        assert body["target_duration_seconds"] is None
        assert body["actual_duration_seconds"] is None
        assert body["assets"] == []
    finally:
        stack.client.__exit__(None, None, None)


def test_unreadable_mp3_duration_does_not_fail_delivery(tmp_path, caplog):
    caplog.set_level("WARNING")
    audio = mp3_bytes()
    stack = build_stack(tmp_path, music=ScriptedComfy(audio=audio))
    try:
        created = _post(stack, _body(duration_mode="full_song", target_duration_seconds=240, seed=11))
        assert created.status_code == 202, created.text
        task_id = created.json()["task_id"]
        drain(stack.settings, stack.registry)
        detail = stack.client.get(f"/v1/music/generations/{task_id}", headers=stack.headers)
        body = detail.json()
        assert body["status"] == "succeeded"
        assert body["target_duration_seconds"] == 240
        assert body["actual_duration_seconds"] is None
        assert "error" not in body
        downloaded = stack.client.get(body["assets"][0]["url"])
        assert downloaded.status_code == 200
        assert downloaded.content == audio
        stored = get_task(stack.settings, task_id)
        assert stored.status == "succeeded"
        assert stored.params["actual_duration_seconds"] is None
        assert stored.params["target_duration_seconds"] == 240
        messages = " ".join(record.getMessage() for record in caplog.records)
        assert "duration unreadable" in messages
        assert LYRICS not in messages
        assert "signature=" not in messages
    finally:
        stack.client.__exit__(None, None, None)


def test_inconsistent_xing_duration_does_not_fail_delivery(tmp_path):
    audio = measured_mp3(1, xing_frames=25)
    stack = build_stack(tmp_path / "xing-mismatch", music=ScriptedComfy(audio=audio))
    try:
        created = _post(stack, _body(duration_mode="full_song", target_duration_seconds=240, seed=13))
        drain(stack.settings, stack.registry)
        task_id = created.json()["task_id"]
        body = stack.client.get(f"/v1/music/generations/{task_id}", headers=stack.headers).json()
        assert body["status"] == "succeeded"
        assert body["target_duration_seconds"] == 240
        assert body["actual_duration_seconds"] is None
        assert "error" not in body
        downloaded = stack.client.get(body["assets"][0]["url"])
        assert downloaded.status_code == 200
        assert downloaded.content == audio
    finally:
        stack.client.__exit__(None, None, None)


def test_duration_probe_exception_does_not_fail_delivery(tmp_path, monkeypatch):
    audio = measured_mp3()
    stack = build_stack(tmp_path / "raise", music=ScriptedComfy(audio=audio))

    def explode(_data):
        raise RuntimeError("probe failed")

    monkeypatch.setattr("inference.jobs.worker.read_mp3_duration_seconds", explode)
    try:
        created = _post(stack, _body(duration_mode="clip", target_duration_seconds=30))
        drain(stack.settings, stack.registry)
        task_id = created.json()["task_id"]
        body = stack.client.get(f"/v1/music/generations/{task_id}", headers=stack.headers).json()
        assert body["status"] == "succeeded"
        assert body["actual_duration_seconds"] is None
        assert body["target_duration_seconds"] == 30
        downloaded = stack.client.get(body["assets"][0]["url"])
        assert downloaded.content == audio
    finally:
        stack.client.__exit__(None, None, None)


def test_music_timeout_does_not_change_image_or_video(tmp_path):
    loaded = load_settings({"INFERENCE_API_KEY": API_KEY})
    assert loaded.music_task_timeout == 14400.0
    assert loaded.image_task_timeout == 1800.0
    assert loaded.video_task_timeout == 3600.0
    overridden = load_settings({"INFERENCE_API_KEY": API_KEY, "MUSIC_TASK_TIMEOUT_SECONDS": "20000"})
    assert overridden.music_task_timeout == 20000.0
    assert overridden.image_task_timeout == 1800.0
    assert overridden.video_task_timeout == 3600.0
    image_only = load_settings({"INFERENCE_API_KEY": API_KEY, "IMAGE_TASK_TIMEOUT_SECONDS": "90"})
    assert image_only.image_task_timeout == 90.0
    assert image_only.music_task_timeout == 14400.0
    assert image_only.video_task_timeout == 3600.0

    aged = time.time() - 100
    stack = build_stack(
        tmp_path,
        music=ScriptedComfy(mode="pending", audio=mp3_bytes()),
        image=ScriptedComfy(mode="pending", image=png_bytes(1024, 1024)),
        music_task_timeout=14400,
        image_task_timeout=1,
        video_task_timeout=1,
    )
    try:
        audio = create_task(
            stack.settings,
            media_type="audio",
            model="MiniMax-Music3",
            mode="t2m",
            prompt="long",
            params={"caption": "long", "lyrics": "", "max_duration": 240.0, "seed": 1},
            provider="comfyui_minimax_music3",
        )
        update_task(stack.settings, audio.id, status="submitting", started_at=aged)
        mark_running(stack.settings, audio.id, "prompt-audio")
        image = create_task(
            stack.settings,
            media_type="image",
            model="MiniMax-H3-Image",
            mode="t2i",
            prompt="lake",
            params={"size": "1024x1024"},
            provider="comfyui_image",
        )
        update_task(stack.settings, image.id, status="submitting", started_at=aged)
        mark_running(stack.settings, image.id, "prompt-image")

        audio_stop = threading.Event()

        def keep_running(_provider_task_id):
            audio_stop.set()
            return ProviderTaskStatus("executing", "running")

        stack.registry.music.poll = keep_running
        process_one(stack.settings, stack.registry.music, "audio", "manual-audio", audio_stop)
        assert get_task(stack.settings, audio.id).status == "running"
        assert get_task(stack.settings, audio.id).error_code is None

        process_one(stack.settings, stack.registry.image, "image", "manual-image", threading.Event())
        image_task = get_task(stack.settings, image.id)
        assert image_task.status == "failed"
        assert image_task.error_code == "PROVIDER_TIMEOUT"
        assert get_task(stack.settings, audio.id).status == "running"
    finally:
        stack.client.__exit__(None, None, None)

    short_music = build_stack(
        tmp_path / "short-music",
        music=ScriptedComfy(mode="pending", audio=mp3_bytes()),
        music_task_timeout=10,
        image_task_timeout=14400,
        video_task_timeout=14400,
    )
    try:
        audio = create_task(
            short_music.settings,
            media_type="audio",
            model="MiniMax-Music3",
            mode="t2m",
            prompt="expired",
            params={"caption": "expired", "lyrics": "", "max_duration": 300.0, "seed": 2},
            provider="comfyui_minimax_music3",
        )
        update_task(short_music.settings, audio.id, status="submitting", started_at=time.time() - 50)
        mark_running(short_music.settings, audio.id, "prompt-audio")
        video = create_task(
            short_music.settings,
            media_type="video",
            model="MiniMax-H3",
            mode="t2v",
            prompt="scene",
            params={"duration": 5},
            provider="comfyui_video",
        )
        update_task(short_music.settings, video.id, status="submitting", started_at=time.time() - 50)
        mark_running(short_music.settings, video.id, "prompt-video")
        video_stop = threading.Event()

        def keep_video(_provider_task_id):
            video_stop.set()
            return ProviderTaskStatus("executing", "running")

        short_music.registry.video.poll = keep_video
        process_one(short_music.settings, short_music.registry.music, "audio", "manual-audio", threading.Event())
        process_one(short_music.settings, short_music.registry.video, "video", "manual-video", video_stop)
        assert get_task(short_music.settings, audio.id).status == "failed"
        assert get_task(short_music.settings, audio.id).error_code == "PROVIDER_TIMEOUT"
        assert get_task(short_music.settings, video.id).status == "running"
    finally:
        short_music.client.__exit__(None, None, None)


def test_image_and_video_responses_do_not_gain_music_duration_fields(tmp_path):
    stack = build_stack(tmp_path, image=ScriptedComfy(image=png_bytes(1024, 1024)))
    try:
        image = stack.client.post(
            "/v1/images/generations",
            headers=stack.headers,
            json={"model": "MiniMax-H3-Image", "prompt": "A cinematic mountain lake", "size": "1024x1024"},
        )
        assert image.status_code == 202, image.text
        assert "duration_mode" not in image.json()
        assert "target_duration_seconds" not in image.json()
        assert "actual_duration_seconds" not in image.json()
        video = stack.client.post(
            "/v2/video_generation",
            headers={**stack.headers, "content-type": "application/json"},
            json=video_payload(),
        )
        assert video.status_code == 200, video.text
        assert "duration_mode" not in video.text
        assert "target_duration_seconds" not in video.text
        drain(stack.settings, stack.registry)
        image_body = stack.client.get(
            f"/v1/images/generations/{image.json()['task_id']}",
            headers=stack.headers,
        ).json()
        assert image_body["status"] == "succeeded"
        assert "duration_mode" not in image_body
        assert "actual_duration_seconds" not in image_body
        video_body = stack.client.get(
            f"/v2/query/video_generation/{video.json()['task_id']}",
            headers=stack.headers,
        ).json()
        assert video_body["task"]["status"] == "succeeded"
        assert "duration_mode" not in video_body["task"]
        image_task = get_task(stack.settings, image.json()["task_id"])
        video_task = get_task(stack.settings, video.json()["task_id"])
        assert "duration_mode" not in image_task.params
        assert "actual_duration_seconds" not in image_task.params
        assert "duration_mode" not in video_task.params
        assert "actual_duration_seconds" not in video_task.params
        assert image_task.params["size"] == "1024x1024"
    finally:
        stack.client.__exit__(None, None, None)
