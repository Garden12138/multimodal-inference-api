import hashlib
import math
import threading
import time
from urllib.parse import parse_qs, urlsplit

from inference.assets.storage import resolve_key
from inference.config import ROOT
from inference.db.repository import create_task, get_asset, get_task, init_db, mark_running, update_task, write_recovery_prompt
from inference.errors import ProviderError
from inference.jobs.scheduler import drain
from inference.jobs.worker import process_one
from inference.providers.comfyui.client import ComfyUIClient, HttpResponse, safe_subfolder
from inference.providers.comfyui.music import extract_audio, interpret_music_history, looks_like_mp3
from inference.workflows.music import SEED_MAX, bounded_audio_frames, prepare_music_workflow
from tests.helpers import FakeTransport, ScriptedComfy, build_stack, make_settings, mp3_bytes, png_bytes

LYRICS = "UNIQUE_LYRICS_TOKEN_SHOULD_NOT_LOG"


def _music_body(**extra):
    body = {
        "model": "MiniMax-Music3",
        "caption": "warm Rhodes piano and dusty drums",
        "lyrics": "[Verse]\n" + LYRICS,
        "max_duration": 60,
        "seed": 118845391452212,
    }
    body.update(extra)
    return body


def _post(stack, body=None, **kwargs):
    headers = dict(stack.headers)
    headers.update(kwargs.pop("headers", {}))
    return stack.client.post("/v1/music/generations", headers=headers, json=body if body is not None else _music_body(), **kwargs)


def test_music_auth_cidr_and_input_validation(tmp_path):
    stack = build_stack(tmp_path)
    try:
        missing = stack.client.post("/v1/music/generations", json=_music_body())
        assert missing.status_code == 401
        outsider = stack.client.__class__(stack.client.app, client=("10.1.1.1", 9))
        denied = outsider.post("/v1/music/generations", headers=stack.headers, json=_music_body())
        assert denied.status_code == 403
        image_denied = outsider.post(
            "/v1/images/generations",
            headers=stack.headers,
            json={"model": "MiniMax-H3-Image", "prompt": "lake", "size": "1024x1024"},
        )
        assert image_denied.status_code == 403
        wrong_type = stack.client.post(
            "/v1/music/generations",
            headers={**stack.headers, "content-type": "text/plain"},
            content=b"{}",
        )
        assert wrong_type.status_code == 415
        malformed = stack.client.post(
            "/v1/music/generations",
            headers={**stack.headers, "content-type": "application/json"},
            content=b"{",
        )
        assert malformed.status_code == 400
        assert malformed.json()["error"]["code"] == "BAD_JSON"
        not_object = stack.client.post(
            "/v1/music/generations",
            headers={**stack.headers, "content-type": "application/json"},
            content=b"[1]",
        )
        assert not_object.status_code == 400
        cases = [
            {"model": "other"},
            {"caption": "  "},
            {"caption": 1},
            {"lyrics": 1},
            {"lyrics": None},
            {"max_duration": 0},
            {"max_duration": -5},
            {"max_duration": True},
            {"seed": -1},
            {"seed": True},
            {"cfg_scale": 1.7},
            {"prompt": "lake"},
        ]
        for extra in cases:
            response = _post(stack, _music_body(**extra))
            assert response.status_code == 422, extra
            assert response.json()["error"]["code"] == "INPUT_INVALID"
        float_seed = stack.client.post(
            "/v1/music/generations",
            headers={**stack.headers, "content-type": "application/json"},
            content=b'{"model":"MiniMax-Music3","caption":"warm","max_duration":60,"seed":1.5}',
        )
        assert float_seed.status_code == 422
        string_duration = stack.client.post(
            "/v1/music/generations",
            headers={**stack.headers, "content-type": "application/json"},
            content=b'{"model":"MiniMax-Music3","caption":"warm","max_duration":"60"}',
        )
        assert string_duration.status_code == 422
        assert stack.music.prompt_calls == []
        assert "192.168.10.35" not in "".join(call["url"] for call in stack.music.transport.calls)
    finally:
        stack.client.__exit__(None, None, None)

    tiny = build_stack(tmp_path / "tiny", max_body_bytes=32)
    try:
        oversized = _post(tiny, _music_body(caption="x" * 80))
        assert oversized.status_code == 413
        assert oversized.json()["error"]["code"] == "BODY_TOO_LARGE"
        assert tiny.music.prompt_calls == []
    finally:
        tiny.client.__exit__(None, None, None)


def test_music_success_registers_mp3_and_keeps_baseline(tmp_path, caplog):
    caplog.set_level("INFO")
    audio = mp3_bytes()
    music = ScriptedComfy(audio=audio)
    stack = build_stack(tmp_path, music=music)
    try:
        created = _post(stack)
        assert created.status_code == 202, created.text
        queued = created.json()
        assert queued["status"] == "queued"
        assert queued["model"] == "MiniMax-Music3"
        assert queued["max_duration"] == 60
        assert queued["seed"] == 118845391452212
        assert LYRICS not in created.text
        task_id = queued["task_id"]
        waiting = stack.client.get(f"/v1/music/generations/{task_id}", headers=stack.headers).json()
        assert waiting["status"] == "queued"
        assert waiting["assets"] == []
        assert drain(stack.settings, stack.registry) == 1
        body = stack.client.get(f"/v1/music/generations/{task_id}", headers=stack.headers)
        assert body.status_code == 200, body.text
        payload = body.json()
        assert payload["status"] == "succeeded"
        assert payload["max_duration"] == 60
        assert payload["seed"] == 118845391452212
        assert LYRICS not in body.text
        asset = payload["assets"][0]
        assert asset["filename"] == f"{task_id}.mp3"
        assert asset["mime_type"] == "audio/mpeg"
        assert asset["sha256"] == hashlib.sha256(audio).hexdigest()
        assert asset["size_bytes"] == len(audio)
        assert asset["url"].startswith("/v1/files/")
        downloaded = stack.client.get(asset["url"])
        assert downloaded.status_code == 200, downloaded.text
        assert downloaded.content == audio
        assert downloaded.headers["content-type"].startswith("audio/mpeg")
        assert downloaded.headers["content-disposition"].startswith("inline")
        assert downloaded.headers["x-content-type-options"] == "nosniff"
        with_bearer = stack.client.get(f"/v1/files/{asset['asset_id']}", headers=stack.headers)
        assert with_bearer.status_code == 200
        assert with_bearer.content == audio
        workflow = music.prompt_calls[0]["json"]["prompt"]
        assert workflow["37:13"]["inputs"]["caption"] == "warm Rhodes piano and dusty drums"
        assert workflow["37:13"]["inputs"]["lyrics"] == "[Verse]\n" + LYRICS
        assert workflow["37:13"]["inputs"]["max_duration"] == 60
        assert workflow["37:13"]["inputs"]["cfg_scale"] == 1.7
        assert workflow["37:13"]["inputs"]["seed"] == ["37:38", 0]
        assert workflow["37:38"]["inputs"]["seed"] == 118845391452212
        assert workflow["37:9"]["inputs"]["steps"] == 30
        assert workflow["37:9"]["inputs"]["sampler_name"] == "euler"
        assert workflow["37:42"]["inputs"]["tile_size"] == 1536
        assert workflow["37:43"]["inputs"]["switch"] is True
        assert workflow["35"]["inputs"]["format"] == "mp3"
        assert workflow["35"]["inputs"]["format.quality"] == "V0"
        assert workflow["35"]["inputs"]["filename_prefix"] == f"audio/inference_{task_id}"
        assert "Lo-fi hip-hop" not in workflow["37:13"]["inputs"]["caption"]
        view_calls = [call["url"] for call in music.transport.calls if "/view?" in call["url"]]
        assert view_calls
        query = parse_qs(urlsplit(view_calls[0]).query)
        assert query["filename"] == ["clip.mp3"]
        assert query["subfolder"] == ["audio"]
        assert query["type"] == ["output"]
        assert all(call["url"].startswith("http://127.0.0.1:8191/") for call in music.transport.calls)
        assert all("192.168.10.35" not in call["url"] for call in music.transport.calls)
        assert not any(LYRICS in record.getMessage() for record in caplog.records if record.name.startswith("inference"))
        image_miss = stack.client.get(f"/v1/images/generations/{task_id}", headers=stack.headers)
        assert image_miss.status_code == 404
        assert len(music.prompt_calls) == 1

        omitted = _post(stack, {"model": "MiniMax-Music3", "caption": "solo piano", "max_duration": 15, "seed": 0})
        assert omitted.status_code == 202, omitted.text
        assert omitted.json()["max_duration"] == 15
        assert omitted.json()["seed"] == 0
        drain(stack.settings, stack.registry)
        second = music.prompt_calls[1]["json"]["prompt"]
        assert second["37:13"]["inputs"]["max_duration"] == 15
        assert second["37:13"]["inputs"]["lyrics"] == ""
        assert second["37:38"]["inputs"]["seed"] == 0
        generated = _post(stack, {"model": "MiniMax-Music3", "caption": "night bus", "max_duration": 90})
        assert generated.status_code == 202, generated.text
        generated_seed = generated.json()["seed"]
        assert isinstance(generated_seed, int) and 0 <= generated_seed < 2**63
        drain(stack.settings, stack.registry)
        third = music.prompt_calls[2]["json"]["prompt"]
        assert third["37:13"]["inputs"]["max_duration"] == 90
        assert third["37:38"]["inputs"]["seed"] == generated_seed
        assert len(music.prompt_calls) == 3
    finally:
        stack.client.__exit__(None, None, None)


def test_music_history_and_output_discovery():
    assert looks_like_mp3(mp3_bytes()) is True
    assert looks_like_mp3(b"\xff\xfb\x90\x00" + b"\x00" * 8) is True
    assert looks_like_mp3(b"") is False
    assert looks_like_mp3(b"not-an-mp3") is False
    record = {
        "outputs": {
            "99": {"audio": [{"filename": "other.mp3", "subfolder": "", "type": "output"}]},
            "35": {
                "images": [{"filename": "ignore.png", "subfolder": "", "type": "output"}],
                "audio": [
                    {"filename": "../escape.mp3", "subfolder": "", "type": "output"},
                    {"filename": "clip.mp3", "subfolder": "audio", "type": "output"},
                ],
            },
        }
    }
    assert extract_audio(record) == [{"filename": "clip.mp3", "subfolder": "audio", "type": "output"}]
    assert interpret_music_history("p", {})[0].normalized == "running"
    running = interpret_music_history("p", {"p": {"status": {"status_str": "executing", "completed": False}}})
    assert running[0].normalized == "running"
    failed = interpret_music_history("p", {"p": {"status": {"status_str": "error", "completed": True}, "outputs": {}}})
    assert failed[0].normalized == "failed"
    assert failed[0].error_code == "PROVIDER_REJECTED"
    missing = interpret_music_history(
        "p",
        {"p": {"status": {"status_str": "success", "completed": True}, "outputs": {"35": {"images": []}}}},
    )
    assert missing[0].normalized == "failed"
    assert missing[0].error_code == "RESULT_NOT_FOUND"
    success = interpret_music_history(
        "p",
        {
            "p": {
                "status": {"status_str": "success", "completed": True},
                "outputs": {"35": {"audio": [{"filename": "clip.mp3", "subfolder": "audio", "type": "output"}]}},
            }
        },
    )
    assert success[0].normalized == "succeeded"
    unknown = interpret_music_history("p", {"p": {"status": {"status_str": "weird", "completed": True}, "outputs": {}}})
    assert unknown[0].normalized == "failed"


def test_music_submit_rejection_timeout_and_invalid_output(tmp_path):
    rejected = build_stack(tmp_path / "reject", music=ScriptedComfy(mode="reject", audio=mp3_bytes()))
    try:
        created = _post(rejected)
        drain(rejected.settings, rejected.registry)
        body = rejected.client.get(f"/v1/music/generations/{created.json()['task_id']}", headers=rejected.headers).json()
        assert body["status"] == "failed"
        assert body["error"]["code"] == "PROVIDER_REJECTED"
        assert body["assets"] == []
        drain(rejected.settings, rejected.registry)
        assert len(rejected.music.prompt_calls) == 1
    finally:
        rejected.client.__exit__(None, None, None)

    node_error = build_stack(tmp_path / "node", music=ScriptedComfy(mode="node_error", audio=mp3_bytes()))
    try:
        created = _post(node_error)
        drain(node_error.settings, node_error.registry)
        body = node_error.client.get(f"/v1/music/generations/{created.json()['task_id']}", headers=node_error.headers).json()
        assert body["status"] == "failed"
        assert body["error"]["code"] == "PROVIDER_REJECTED"
        assert len(node_error.music.prompt_calls) == 1
    finally:
        node_error.client.__exit__(None, None, None)

    for name, mode in (("timeout", "timeout"), ("disconnect", "disconnect"), ("empty", "empty")):
        stack = build_stack(tmp_path / name, music=ScriptedComfy(mode=mode, audio=mp3_bytes()))
        try:
            created = _post(stack)
            drain(stack.settings, stack.registry)
            body = stack.client.get(f"/v1/music/generations/{created.json()['task_id']}", headers=stack.headers).json()
            assert body["status"] == "needs_review", name
            assert body["attention_required"] is True
            assert body["error"]["code"] == "SUBMISSION_UNCERTAIN"
            drain(stack.settings, stack.registry)
            assert len(stack.music.prompt_calls) == 1
            assert get_task(stack.settings, created.json()["task_id"]).status == "needs_review"
        finally:
            stack.client.__exit__(None, None, None)

    invalid = build_stack(tmp_path / "invalid", music=ScriptedComfy(audio=b"this is not an mp3 file"))
    try:
        created = _post(invalid)
        drain(invalid.settings, invalid.registry)
        body = invalid.client.get(f"/v1/music/generations/{created.json()['task_id']}", headers=invalid.headers).json()
        assert body["status"] == "failed"
        assert body["error"]["code"] == "RESULT_INVALID"
        drain(invalid.settings, invalid.registry)
        assert len(invalid.music.prompt_calls) == 1
    finally:
        invalid.client.__exit__(None, None, None)

    upstream_error = build_stack(tmp_path / "fail", music=ScriptedComfy(mode="fail", audio=mp3_bytes()))
    try:
        created = _post(upstream_error)
        drain(upstream_error.settings, upstream_error.registry)
        body = upstream_error.client.get(
            f"/v1/music/generations/{created.json()['task_id']}",
            headers=upstream_error.headers,
        ).json()
        assert body["status"] == "failed"
        assert body["error"]["code"] == "PROVIDER_REJECTED"
        assert len(upstream_error.music.prompt_calls) == 1
    finally:
        upstream_error.client.__exit__(None, None, None)


def test_music_poll_retry_restart_and_timeout(tmp_path):
    music = ScriptedComfy(audio=mp3_bytes())
    music.poll_failures = 1
    music.poll_connection_failures = 1
    music.view_failures = 1
    stack = build_stack(tmp_path / "retry", music=music)
    try:
        created = _post(stack)
        drain(stack.settings, stack.registry)
        assert get_task(stack.settings, created.json()["task_id"]).status == "succeeded"
        assert len(music.prompt_calls) == 1
        assert music.polls >= 3
    finally:
        stack.client.__exit__(None, None, None)

    restarted = build_stack(tmp_path / "restart", music=ScriptedComfy(audio=mp3_bytes(), prompt_id="prompt-1"))
    try:
        known = create_task(
            restarted.settings,
            media_type="audio",
            model="MiniMax-Music3",
            mode="t2m",
            prompt="known",
            params={"caption": "known", "lyrics": "", "max_duration": 60, "seed": 3},
            provider="comfyui_minimax_music3",
        )
        update_task(restarted.settings, known.id, status="submitting", started_at=time.time())
        mark_running(restarted.settings, known.id, "prompt-1")
        lost = create_task(
            restarted.settings,
            media_type="audio",
            model="MiniMax-Music3",
            mode="t2m",
            prompt="lost",
            params={"caption": "lost", "lyrics": "", "max_duration": 60, "seed": 4},
            provider="comfyui_minimax_music3",
        )
        update_task(restarted.settings, lost.id, status="submitting", started_at=time.time())
        recoverable = create_task(
            restarted.settings,
            media_type="audio",
            model="MiniMax-Music3",
            mode="t2m",
            prompt="recoverable",
            params={"caption": "recoverable", "lyrics": "", "max_duration": 60, "seed": 5},
            provider="comfyui_minimax_music3",
        )
        update_task(restarted.settings, recoverable.id, status="submitting", started_at=time.time())
        write_recovery_prompt(restarted.settings, recoverable.id, "prompt-1")
        init_db(restarted.settings)
        assert get_task(restarted.settings, known.id).status == "running"
        assert get_task(restarted.settings, known.id).provider_task_id == "prompt-1"
        assert get_task(restarted.settings, lost.id).status == "needs_review"
        assert get_task(restarted.settings, recoverable.id).status == "running"
        assert drain(restarted.settings, restarted.registry) >= 1
        assert get_task(restarted.settings, known.id).status == "succeeded"
        assert get_task(restarted.settings, recoverable.id).status == "succeeded"
        assert get_task(restarted.settings, lost.id).status == "needs_review"
        assert restarted.music.prompt_calls == []
    finally:
        restarted.client.__exit__(None, None, None)

    timed = build_stack(
        tmp_path / "timeout",
        music=ScriptedComfy(mode="pending", audio=mp3_bytes()),
        music_task_timeout=1,
    )
    try:
        task = create_task(
            timed.settings,
            media_type="audio",
            model="MiniMax-Music3",
            mode="t2m",
            prompt="slow",
            params={"caption": "slow", "lyrics": "", "max_duration": 60, "seed": 6},
            provider="comfyui_minimax_music3",
        )
        update_task(timed.settings, task.id, status="submitting", started_at=time.time() - 50)
        mark_running(timed.settings, task.id, "prompt-1")
        drain(timed.settings, timed.registry)
        current = get_task(timed.settings, task.id)
        assert current.status == "failed"
        assert current.error_code == "PROVIDER_TIMEOUT"
        assert timed.music.prompt_calls == []
    finally:
        timed.client.__exit__(None, None, None)


def test_music_signature_tamper_and_missing_file(tmp_path):
    stack = build_stack(tmp_path, music=ScriptedComfy(audio=mp3_bytes()))
    try:
        created = _post(stack)
        drain(stack.settings, stack.registry)
        task_id = created.json()["task_id"]
        payload = stack.client.get(f"/v1/music/generations/{task_id}", headers=stack.headers).json()
        asset_id = payload["assets"][0]["asset_id"]
        expired = stack.client.get(f"/v1/files/{asset_id}?expires=1&signature={'ab' * 32}")
        assert expired.status_code == 403
        future = int(time.time()) + 100
        invalid = stack.client.get(f"/v1/files/{asset_id}?expires={future}&signature={'cd' * 32}")
        assert invalid.status_code == 403
        asset = get_asset(stack.settings, asset_id)
        path = resolve_key(stack.settings.data_dir, asset.storage_key)
        path.write_bytes(mp3_bytes() + b"tamper")
        tampered = stack.client.get(payload["assets"][0]["url"], headers=stack.headers)
        assert tampered.status_code == 409
        assert tampered.json()["error"]["code"] == "FILE_TAMPERED"
        path.unlink()
        missing = stack.client.get(f"/v1/files/{asset_id}", headers=stack.headers)
        assert missing.status_code == 404
        assert get_task(stack.settings, task_id).status == "succeeded"
    finally:
        stack.client.__exit__(None, None, None)


def test_audio_worker_does_not_block_image_or_video(tmp_path):
    settings = make_settings(tmp_path / "claims")
    init_db(settings)
    create_task(
        settings,
        media_type="audio",
        model="MiniMax-Music3",
        mode="t2m",
        prompt="song",
        params={"caption": "song", "lyrics": "", "max_duration": 60, "seed": 1},
        provider="comfyui_minimax_music3",
    )
    create_task(
        settings,
        media_type="image",
        model="MiniMax-H3-Image",
        mode="t2i",
        prompt="lake",
        params={"size": "1024x1024", "width": 1024, "height": 1024},
        provider="comfyui_h3_image",
    )
    create_task(
        settings,
        media_type="video",
        model="MiniMax-H3",
        mode="t2v",
        prompt="cat",
        params={"ratio": "16:9"},
        provider="comfyui_h3_video",
    )
    from inference.db.repository import claim_next

    audio = claim_next(settings, "audio", "audio-0")
    image = claim_next(settings, "image", "image-0")
    video = claim_next(settings, "video", "video-0")
    assert audio.media_type == "audio"
    assert image.media_type == "image"
    assert video.media_type == "video"
    assert claim_next(settings, "audio", "audio-1") is None

    image_comfy = ScriptedComfy(image=png_bytes(1024, 1024))
    music = ScriptedComfy(audio=mp3_bytes())
    stack = build_stack(tmp_path / "lanes", image=image_comfy, music=music)
    entered = threading.Event()
    release = threading.Event()
    original = stack.registry.music.submit

    def blocking(task):
        entered.set()
        assert release.wait(5)
        return original(task)

    stack.registry.music.submit = blocking
    worker = None
    try:
        audio_id = _post(stack).json()["task_id"]
        image_id = stack.client.post(
            "/v1/images/generations",
            headers=stack.headers,
            json={"model": "MiniMax-H3-Image", "prompt": "lake", "size": "1024x1024"},
        ).json()["task_id"]
        stop = threading.Event()
        worker = threading.Thread(
            target=process_one,
            args=(stack.settings, stack.registry.music, "audio", "audio-0", stop),
        )
        worker.start()
        assert entered.wait(5)
        assert process_one(stack.settings, stack.registry.image, "image", "image-0", stop) is True
        assert get_task(stack.settings, image_id).status == "succeeded"
        assert music.prompt_calls == []
        assert len(image_comfy.prompt_calls) == 1
        release.set()
        worker.join(5)
        assert not worker.is_alive()
        assert get_task(stack.settings, audio_id).status == "succeeded"
        assert len(music.prompt_calls) == 1
    finally:
        release.set()
        if worker is not None:
            worker.join(2)
        stack.client.__exit__(None, None, None)


def test_music_health_outage_does_not_change_image_health(tmp_path):
    missing = build_stack(tmp_path / "missing", music_workflow=tmp_path / "missing.json")
    try:
        health = missing.client.get("/v1/health", headers=missing.headers)
        assert health.status_code == 200
        body = health.json()
        assert body["status"] == "ok"
        assert body["providers"]["image"]["status"] == "ok"
        assert body["providers"]["video"]["status"] == "ok"
        assert body["providers"]["music"]["status"] == "degraded"
        assert body["providers"]["music"]["reachable"] is True
        assert body["providers"]["music"]["workflows"]["t2m"] is False
        assert missing.client.get("/healthz").status_code == 200
        created = _post(missing)
        drain(missing.settings, missing.registry)
        failed = missing.client.get(f"/v1/music/generations/{created.json()['task_id']}", headers=missing.headers).json()
        assert failed["status"] == "failed"
        assert failed["error"]["code"] == "WORKFLOW_NOT_READY"
        assert missing.music.prompt_calls == []
    finally:
        missing.client.__exit__(None, None, None)

    down = ScriptedComfy(audio=mp3_bytes())

    def boom(_call):
        raise ConnectionError("down")

    down.transport.handler = boom
    stack = build_stack(tmp_path / "down", music=down)
    try:
        health = stack.client.get("/v1/health", headers=stack.headers).json()
        assert health["status"] == "ok"
        assert health["providers"]["image"]["status"] == "ok"
        assert health["providers"]["music"]["status"] == "unreachable"
        assert health["providers"]["music"]["reachable"] is False
        assert stack.client.get("/healthz").json() == {"status": "ok"}
        degraded = stack.client.get("/v2/health", headers=stack.headers)
        assert degraded.status_code == 200
    finally:
        stack.client.__exit__(None, None, None)

    bad_stats = ScriptedComfy(audio=mp3_bytes())
    original = bad_stats.handle

    def degraded_stats(call):
        if call["url"].endswith("/system_stats"):
            return HttpResponse(500, {"content-type": "application/json"}, b"{}")
        return original(call)

    bad_stats.transport.handler = degraded_stats
    degraded_stack = build_stack(tmp_path / "degraded", music=bad_stats)
    try:
        health = degraded_stack.client.get("/v1/health", headers=degraded_stack.headers).json()
        assert health["providers"]["music"]["status"] == "degraded"
        assert health["providers"]["image"]["status"] == "ok"
        assert health["status"] == "ok"
    finally:
        degraded_stack.client.__exit__(None, None, None)

    broken = build_stack(tmp_path / "broken")
    try:
        def explode():
            raise RuntimeError("music health exploded")

        broken.registry.music.health = explode
        health = broken.client.get("/v1/health", headers=broken.headers)
        assert health.status_code == 200
        body = health.json()
        assert body["status"] == "ok"
        assert body["providers"]["image"]["status"] == "ok"
        assert body["providers"]["video"]["status"] == "ok"
        assert body["providers"]["music"]["status"] == "degraded"
        assert broken.client.get("/healthz").status_code == 200
    finally:
        broken.client.__exit__(None, None, None)


def test_audio_rows_do_not_disturb_existing_image_and_video(tmp_path):
    stack = build_stack(tmp_path)
    try:
        image = create_task(
            stack.settings,
            media_type="image",
            model="MiniMax-H3-Image",
            mode="t2i",
            prompt="lake",
            params={"size": "1024x1024", "width": 1024, "height": 1024},
            provider="comfyui_h3_image",
        )
        video = create_task(
            stack.settings,
            media_type="video",
            model="MiniMax-H3",
            mode="t2v",
            prompt="cat",
            params={"ratio": "16:9"},
            provider="comfyui_h3_video",
        )
        created = _post(stack)
        assert created.status_code == 202
        audio_id = created.json()["task_id"]
        init_db(stack.settings)
        assert get_task(stack.settings, image.id).media_type == "image"
        assert get_task(stack.settings, image.id).status == "queued"
        assert get_task(stack.settings, video.id).media_type == "video"
        assert get_task(stack.settings, audio_id).media_type == "audio"
        image_body = stack.client.get(f"/v1/images/generations/{image.id}", headers=stack.headers)
        assert image_body.status_code == 200
        assert image_body.json()["status"] == "queued"
        video_body = stack.client.get(f"/v2/query/video_generation/{video.id}", headers=stack.headers)
        assert video_body.status_code == 200
        assert video_body.json()["task"]["status"] == "queued"
        assert stack.client.get(f"/v1/music/generations/{image.id}", headers=stack.headers).status_code == 404
        assert stack.client.get(f"/v1/music/generations/not-a-task", headers=stack.headers).status_code == 404
    finally:
        stack.client.__exit__(None, None, None)


def _raw_music(stack, payload: bytes):
    return stack.client.post(
        "/v1/music/generations",
        headers={**stack.headers, "content-type": "application/json"},
        content=payload,
    )


def test_duration_and_seed_contract(tmp_path):
    stack = build_stack(tmp_path)
    task_id = "ab" * 16
    path = ROOT / "workflows/music/t2m_api.json"
    try:
        rejected = [
            b'{"model":"MiniMax-Music3","caption":"warm","max_duration":0}',
            b'{"model":"MiniMax-Music3","caption":"warm","max_duration":0.039}',
            b'{"model":"MiniMax-Music3","caption":"warm","max_duration":360.04}',
            b'{"model":"MiniMax-Music3","caption":"warm","max_duration":-1}',
            b'{"model":"MiniMax-Music3","caption":"warm","max_duration":true}',
            b'{"model":"MiniMax-Music3","caption":"warm","max_duration":NaN}',
            b'{"model":"MiniMax-Music3","caption":"warm","max_duration":Infinity}',
            b'{"model":"MiniMax-Music3","caption":"warm","max_duration":-Infinity}',
            b'{"model":"MiniMax-Music3","caption":"warm","max_duration":"60"}',
            b'{"model":"MiniMax-Music3","caption":"warm","max_duration":60,"seed":-1}',
            b'{"model":"MiniMax-Music3","caption":"warm","max_duration":60,"seed":18446744073709551616}',
            b'{"model":"MiniMax-Music3","caption":"warm","max_duration":60,"seed":1.5}',
            b'{"model":"MiniMax-Music3","caption":"warm","max_duration":60,"seed":true}',
        ]
        for payload in rejected:
            response = _raw_music(stack, payload)
            assert response.status_code == 422, payload
            assert response.json()["error"]["code"] == "INPUT_INVALID"
        assert stack.music.prompt_calls == []
        for bad_duration in (0, 0.039, 360.04, -1, True, float("nan"), float("inf"), float("-inf"), "60"):
            try:
                prepare_music_workflow(path, "warm", "", bad_duration, 1, task_id)
            except (ValueError, TypeError):
                continue
            raise AssertionError(f"duration reached workflow preparation: {bad_duration}")
        for bad_seed in (-1, SEED_MAX + 1, True):
            try:
                prepare_music_workflow(path, "warm", "", 60, bad_seed, task_id)
            except (ValueError, TypeError):
                continue
            raise AssertionError(f"seed reached workflow preparation: {bad_seed}")

        accepted = (
            (b'{"model":"MiniMax-Music3","caption":"warm piano","max_duration":0.04,"seed":0}', 0.04, 0),
            (b'{"model":"MiniMax-Music3","caption":"warm piano","max_duration":0.08,"seed":1}', 0.08, 1),
            (b'{"model":"MiniMax-Music3","caption":"warm piano","max_duration":15.04,"seed":1}', 15.04, 1),
            (b'{"model":"MiniMax-Music3","caption":"warm piano","max_duration":60,"seed":1}', 60.0, 1),
            (b'{"model":"MiniMax-Music3","caption":"warm piano","max_duration":60.0,"seed":1}', 60.0, 1),
            (b'{"model":"MiniMax-Music3","caption":"warm piano","max_duration":120.0,"seed":1}', 120.0, 1),
            (b'{"model":"MiniMax-Music3","caption":"warm piano","max_duration":360.0,"seed":1}', 360.0, 1),
            (
                b'{"model":"MiniMax-Music3","caption":"warm piano","max_duration":60,"seed":18446744073709551615}',
                60.0,
                SEED_MAX,
            ),
        )
        for payload, duration, seed in accepted:
            before = len(stack.music.prompt_calls)
            response = _raw_music(stack, payload)
            assert response.status_code == 202, response.text
            body = response.json()
            assert isinstance(body["max_duration"], float)
            assert math.isclose(body["max_duration"], duration, rel_tol=0.0, abs_tol=1e-9)
            assert body["seed"] == seed
            assert isinstance(body["seed"], int)
            drain(stack.settings, stack.registry)
            workflow = stack.music.prompt_calls[-1]["json"]["prompt"]
            node_duration = workflow["37:13"]["inputs"]["max_duration"]
            assert isinstance(node_duration, float)
            assert node_duration == body["max_duration"]
            assert math.isclose(node_duration, duration, rel_tol=0.0, abs_tol=1e-9)
            assert workflow["37:38"]["inputs"]["seed"] == seed
            assert isinstance(workflow["37:38"]["inputs"]["seed"], int)
            assert len(stack.music.prompt_calls) == before + 1
        assert bounded_audio_frames(0.04) == 1
        assert bounded_audio_frames(15.04) == 376
        assert bounded_audio_frames(360) == 9000
        prepared = prepare_music_workflow(path, "warm", "", 15.04, 1, task_id)
        assert prepared["37:13"]["inputs"]["max_duration"] == 15.04
        assert "seconds" not in prepared["37:13"]["inputs"] or prepared["37:15"]["inputs"]["seconds"] == ["37:13", 1]
        assert len(stack.music.prompt_calls) == len(accepted)
    finally:
        stack.client.__exit__(None, None, None)


def test_audio_subfolder_and_output_size_are_permanent_failures(tmp_path):
    assert safe_subfolder("") is True
    assert safe_subfolder("audio") is True
    assert safe_subfolder("audio/inference_abc") is True
    assert safe_subfolder("audio\\clips") is True
    assert safe_subfolder("../") is False
    assert safe_subfolder("audio/../") is False
    assert safe_subfolder("audio/../secret") is False
    assert safe_subfolder("/tmp/audio") is False
    assert safe_subfolder("C:/Windows/audio") is False
    assert safe_subfolder("C:\\Windows\\audio") is False
    assert safe_subfolder("\\\\server\\share") is False
    assert safe_subfolder("//server/share") is False
    assert safe_subfolder("audio\\..\\secret") is False
    assert safe_subfolder("audio\x00clip") is False

    calls = []

    def refuse(call):
        calls.append(call)
        raise AssertionError("unsafe view was sent")

    client = ComfyUIClient("http://127.0.0.1:8191", FakeTransport(refuse))
    for subfolder in ("../x", "audio/../x", "/tmp", "C:/x", "\\\\server\\share", "audio\\..\\x", "a\x00b"):
        try:
            client.view("clip.mp3", subfolder, "output", 5)
        except ProviderError as exc:
            assert exc.code == "RESULT_NOT_FOUND"
        else:
            raise AssertionError(f"unsafe subfolder was accepted: {subfolder}")
    assert calls == []

    safe_transport_calls = []

    def allow(call):
        safe_transport_calls.append(call["url"])
        return HttpResponse(200, {"content-type": "audio/mpeg"}, mp3_bytes())

    safe_client = ComfyUIClient("http://127.0.0.1:8191", FakeTransport(allow))
    assert safe_client.view("clip.mp3", "audio/inference", "output", 5).status_code == 200
    assert safe_client.view("clip.mp3", "", "output", 5).status_code == 200
    assert len(safe_transport_calls) == 2

    unsafe = ScriptedComfy(audio=mp3_bytes())
    original = unsafe.handle

    def history_only(call):
        if call["url"].endswith("/prompt") or call["url"].endswith("/system_stats"):
            return original(call)
        if "/history/" in call["url"]:
            unsafe.polls += 1
            return 200, {
                unsafe.prompt_id: {
                    "status": {"status_str": "success", "completed": True},
                    "outputs": {
                        "35": {"audio": [{"filename": "clip.mp3", "subfolder": "audio/../secret", "type": "output"}]}
                    },
                }
            }
        if "/view?" in call["url"]:
            raise AssertionError("view was requested for an unsafe subfolder")
        return original(call)

    unsafe.transport.handler = history_only
    unsafe_stack = build_stack(tmp_path / "path", music=unsafe)
    try:
        created = _post(unsafe_stack)
        drain(unsafe_stack.settings, unsafe_stack.registry)
        body = unsafe_stack.client.get(
            f"/v1/music/generations/{created.json()['task_id']}",
            headers=unsafe_stack.headers,
        ).json()
        assert body["status"] == "failed"
        assert body["error"]["code"] == "RESULT_NOT_FOUND"
        assert len(unsafe.prompt_calls) == 1
        assert not any("/view?" in call["url"] for call in unsafe.transport.calls)
    finally:
        unsafe_stack.client.__exit__(None, None, None)

    oversized = build_stack(
        tmp_path / "large",
        music=ScriptedComfy(audio=mp3_bytes()),
        max_output_audio_bytes=8,
    )
    try:
        created = _post(oversized)
        drain(oversized.settings, oversized.registry)
        body = oversized.client.get(
            f"/v1/music/generations/{created.json()['task_id']}",
            headers=oversized.headers,
        ).json()
        assert body["status"] == "failed"
        assert body["error"]["code"] == "OUTPUT_TOO_LARGE"
        assert len(oversized.music.prompt_calls) == 1
        assert len([call for call in oversized.music.transport.calls if "/view?" in call["url"]]) == 1
        drain(oversized.settings, oversized.registry)
        assert len(oversized.music.prompt_calls) == 1
        assert len([call for call in oversized.music.transport.calls if "/view?" in call["url"]]) == 1
        assert get_task(oversized.settings, created.json()["task_id"]).status == "failed"
    finally:
        oversized.client.__exit__(None, None, None)
