# MiniMax Music3 Integration V1 — Development Specification

- Repository: `Garden12138/multimodal-inference-api`
- Scope: local code implementation only
- Target provider: MiniMax Music3 through ComfyUI
- API service: existing Inference API, port 8090 (unchanged)
- Studio changes: explicitly out of scope

## 1. Goal

Upgrade the existing `multimodal-inference-api` so an external Agent can create an asynchronous MiniMax Music3 generation task, poll its status, and download the resulting MP3 through the Native Inference API.

The caller must not need to know that ComfyUI is the execution backend.

```text
Agent
  -> POST /v1/music/generations
  -> Inference API task queue
  -> Audio Worker
  -> ComfyUI at configured MUSIC_COMFYUI_BASE_URL
  -> MiniMax Music3 workflow
  -> MP3 output
  -> existing asset storage
  -> GET /v1/music/generations/{task_id}
  -> signed MP3 download
```

## 2. Scope and non-goals

### In scope

- Music3 ComfyUI workflow integration
- Music3 Provider
- independent audio task execution using the repository's existing task/worker patterns
- asynchronous Music3 API
- MP3 asset registration, signing, download and integrity checks
- provider health reporting
- mock-based automated tests
- API, architecture, deployment-example and Agent integration documentation

### Out of scope

- `multimodal-creative-studio` UI or API changes
- Git commit, Git push, release tagging
- deployment to 104
- remote `.env` changes
- real GPU generation during this development task
- changes to Image or Video workflow baselines
- model downloads, model conversion, quantization or GPU changes
- OpenAI Audio API compatibility
- streaming generation, task cancellation, multi-user quotas
- changes to existing 8089, 8189, 8190 or 8191 services

## 3. Verified environment facts

### Andy Music3 ComfyUI

The user ran these commands from 104:

```bash
curl --noproxy '*' --connect-timeout 5 --max-time 15 -fsS \
  http://192.168.10.35:8191/system_stats | python3 -m json.tool

curl --noproxy '*' --connect-timeout 5 --max-time 15 -fsS \
  http://192.168.10.35:8191/queue | python3 -m json.tool
```

Both requests succeeded.

Verified endpoint and runtime facts:

| Item | Value |
|---|---|
| Andy address | `192.168.10.35` |
| ComfyUI port | `8191` |
| ComfyUI version | `0.33.0` |
| Python | `3.11.18` |
| PyTorch | `2.7.1+cu118` |
| GPU | NVIDIA GeForce RTX 2080 Ti, 22 GB |
| ComfyUI listen | `0.0.0.0:8191` |
| Current queue at time of check | empty |

The 104 runtime configuration for the new provider should use:

```dotenv
MUSIC_COMFYUI_BASE_URL=http://192.168.10.35:8191
```

For local automated tests, use a mock transport. Do not require the developer workstation to reach Andy.

### Existing API service

- Keep the existing Inference API port `8090`.
- Preserve existing API Key and CIDR protections.
- Preserve existing Image and Video provider behavior.
- Do not change the real server environment in this task.

## 4. Authoritative workflow reference

Use only the bundled original file:

`reference/minimax_music3_t2m_api.json`

It is the exact uploaded ComfyUI API Format workflow. Copy its bytes to:

`workflows/music/t2m_api.json`

Do not reconstruct it from prose, export a replacement, normalize/re-serialize it, or change model/sampling/decoder parameters.

Verified SHA-256:

```text
898a1375bd11481ecb5f8a587946a43819646ccb11a9aa1a5f4ba64159b55980
```

Cursor must verify the source and copied file hashes. If either differs, stop and report the mismatch before implementing workflow mutation.

### Important nodes and fields

| Node ID | Class | Relevant inputs |
|---|---|---|
| `37:13` | `MiniMaxMusic3TextEncode` | `caption`, `lyrics`, `seed`, `max_duration`, `cfg_scale`, `top_k`, `clip` |
| `37:38` | `SeedNode` | `seed` |
| `37:9` | `KSampler` | `steps=30`, `cfg=1.7`, `sampler_name=euler`, `scheduler=simple`, `denoise=1` |
| `37:42` | `VAEDecodeAudioTiled` | `tile_size=1536`, `overlap=64` |
| `37:43` | `ComfySwitchNode` | `switch=true`; `on_true` selects tiled decoder `37:42` |
| `35` | `SaveAudioAdvanced` | `filename_prefix`, `format=mp3`, `format.quality=V0` |

Additional verified graph details:

- `37:13.inputs.seed` references `37:38`.
- `37:15.inputs.seconds` references output index `1` of `37:13`; the duration must be supplied through `37:13.inputs.max_duration`.
- `37:9` is the sampler.
- `37:42` is the tiled audio decoder; `37:43.inputs.switch` is `true` in the verified baseline.
- `35.inputs.audio` references `37:43`.
- Output is MP3, quality `V0`.
- Existing output prefix is `audio/audio_minimax_music3`; runtime must replace it with a task-specific safe prefix to avoid collisions.

Verified model filenames in the workflow:

- `minimax_music3_dit_int8_convrot.safetensors`
- `minimax_music3_text_encoder_pruned_int8_convrot.safetensors`
- `minimax_music3_dav.safetensors`

Verified baseline values include:

- `max_duration=60` in the uploaded example workflow
- `cfg_scale=1.7`
- `top_k=50`
- sampler steps `30`
- sampler `euler`
- scheduler `simple`
- denoise `1`
- tiled decode enabled
- tile size `1536`
- overlap `64`
- MP3 / `V0`

Do not infer that only `15`, `30`, and `60` are supported durations. The bundled workflow proves the value `60` is present in the verified example; it does not establish the full accepted range. Inspect available node schema/source if present. If the range cannot be established from source, validate that the API value is a positive integer and allow ComfyUI validation to reject unsupported values; do not invent an enum.

## 5. API contract

Add:

```http
POST /v1/music/generations
GET  /v1/music/generations/{task_id}
```

Use the existing Bearer API Key, CIDR middleware, error envelope and task conventions.

### 5.1 Create request

Example:

```http
POST /v1/music/generations
Authorization: Bearer <INFERENCE_API_KEY>
Content-Type: application/json
```

```json
{
  "model": "MiniMax-Music3",
  "caption": "Lo-fi hip-hop, chillhop, 78 BPM, warm Rhodes piano, dusty drums...",
  "lyrics": "[Verse]\nWrite lyrics here...",
  "max_duration": 60,
  "seed": 118845391452212
}
```

Fields:

| Field | Requirement |
|---|---|
| `model` | required; exactly `MiniMax-Music3` |
| `caption` | required non-empty string |
| `lyrics` | optional string; default empty string |
| `max_duration` | required positive integer; do not invent a supported-value whitelist |
| `seed` | optional non-negative integer; when omitted, generate a random seed compatible with the workflow's SeedNode |

Reject unknown fields and malformed JSON using the repository's existing error conventions. Respect the existing request-body size limit. Do not copy the long example caption/lyrics from the workflow into every task.

The API must not expose `cfg_scale`, `top_k`, sampler, steps, decoder or output format as caller-controlled fields in V1. These remain fixed by the verified workflow baseline.

On successful enqueue, return HTTP 202, for example:

```json
{
  "task_id": "32-character-task-id",
  "model": "MiniMax-Music3",
  "status": "queued",
  "max_duration": 60
}
```

### 5.2 Query response

```http
GET /v1/music/generations/{task_id}
Authorization: Bearer <INFERENCE_API_KEY>
```

Successful example:

```json
{
  "task_id": "32-character-task-id",
  "model": "MiniMax-Music3",
  "status": "succeeded",
  "max_duration": 60,
  "assets": [
    {
      "asset_id": "32-character-asset-id",
      "filename": "task-id.mp3",
      "mime_type": "audio/mpeg",
      "url": "/v1/files/asset-id?expires=...&signature=...",
      "sha256": "file-sha256",
      "size_bytes": 1234567
    }
  ]
}
```

Reuse the repository's established terminal states:

- `queued`
- `submitting`
- `running`
- `succeeded`
- `failed`
- `needs_review`

For `needs_review`, include `attention_required: true` and a stable error code/message. Do not automatically resubmit a task whose ComfyUI submission outcome is uncertain.

### 5.3 Audio download

Reuse the existing registered asset route:

```http
GET /v1/files/{asset_id}
```

Extend the existing allowlist safely to support `audio/mpeg` and `.mp3`.

- Preserve existing image download behavior.
- Audio response should support browser playback (`Content-Disposition: inline`) where safe.
- Require either the existing valid Bearer authentication or a valid unexpired HMAC-signed asset URL, following current repository conventions.
- Validate the database asset record and SHA-256 before returning bytes.
- Never return a ComfyUI filesystem path or an arbitrary upstream URL.

## 6. Provider and workflow preparation

Follow the current repository's Provider abstraction and ComfyUI client. Do not create a second HTTP stack.

Expected logical provider identity:

`comfyui_minimax_music3`

Expected logical media/mode values:

- media type: `audio`
- mode: `t2m`
- model: `MiniMax-Music3`

Suggested implementation locations (adapt to the actual repository layout):

- `inference/providers/comfyui/music.py`
- `inference/workflows/music.py`
- `inference/api/music.py`
- `workflows/music/t2m_api.json`

Provider operations should follow existing Image/Video provider patterns for:

- health check
- workflow submission
- history polling
- output discovery
- output download

ComfyUI endpoints:

| Operation | Method and path |
|---|---|
| Health | `GET /system_stats` |
| Queue inspection (optional diagnostics) | `GET /queue` |
| Submit | `POST /prompt` |
| Poll | `GET /history/{prompt_id}` |
| Fetch output | `GET /view` with the filename/subfolder/type returned by history |

Parse the history output from node `35`, output key `audio`, and use the returned `filename`, `subfolder`, and `type` to fetch the audio. Do not guess the generated filename. Do not assume a fixed output sequence number.

Workflow preparation may change only:

1. `37:13.inputs.caption`
2. `37:13.inputs.lyrics`
3. `37:13.inputs.max_duration`
4. `37:38.inputs.seed`
5. `35.inputs.filename_prefix`

Use a task-specific filename prefix, for example:

`audio/inference_{task_id}`

Keep all other graph nodes and values unchanged. Add tests that compare the prepared workflow against the baseline after normalizing only those allowed fields. Keep the source workflow manifest/hash check.

Validate downloaded output as a non-empty MP3 using safe filename/path handling and the project's existing asset validation patterns. Avoid adding a new media-processing dependency solely for basic file validation.

## 7. Worker, task persistence and recovery

Inspect the actual current scheduler, worker, repository and database model before coding.

- Reuse the existing task/asset lifecycle and status transitions.
- Add an audio worker lane that does not block Image or Video workers.
- Default to one Music worker because the Music3 model is on one GPU.
- Preserve the existing uncertain-submission and restart-recovery behavior.
- If submission may have reached ComfyUI but the API did not persist the `prompt_id`, mark `needs_review`; never auto-submit a duplicate.
- If an existing DB constraint prevents `audio`, implement only the smallest backward-compatible migration and test old Image/Video rows. Do not create a separate database or rewrite task storage.
- Keep task metadata sufficient to reproduce the request (`caption`, `lyrics`, `max_duration`, `seed`) without logging secrets or dumping full lyrics into ordinary logs.

Suggested configuration additions:

```dotenv
MUSIC_COMFYUI_BASE_URL=http://127.0.0.1:8191
MUSIC_WORKERS=1
MUSIC_POLL_INTERVAL_SECONDS=5
MUSIC_TASK_TIMEOUT_SECONDS=5400
MUSIC_REQUEST_TIMEOUT_SECONDS=120
```

These are application defaults for the new integration, not a deployment instruction. The real 104 value will later be:

```dotenv
MUSIC_COMFYUI_BASE_URL=http://192.168.10.35:8191
```

- Keep the API listener on 8090.
- Do not change actual server `.env` files.
- Do not make API startup fail merely because Andy's Music3 ComfyUI is temporarily unreachable; report provider health as degraded/unreachable.
- Never log API keys.

## 8. Health reporting

Extend the existing authenticated provider health response to include `music`.

Report provider identity and reachable/degraded/unreachable status using the existing health response conventions. A Music3 outage must not break Image/Video health or API liveness.

## 9. Automated tests

Use mocked ComfyUI transport only. Tests must not call `192.168.10.35`, run a real GPU generation, or depend on a running ComfyUI.

Cover at minimum:

1. API authentication and CIDR behavior remains intact.
2. Invalid model, missing/empty caption, invalid lyrics type.
3. Invalid `max_duration` type/value.
4. Invalid seed type/value.
5. Unknown fields and malformed JSON.
6. Workflow hash and required-node validation.
7. Workflow mutation changes only the five allowed fields.
8. ComfyUI submit success and rejection.
9. History pending/running/success/error parsing.
10. Output node `35` audio discovery.
11. MP3 fetch, registration and signed download.
12. Expired/invalid signature and missing/tampered file.
13. Provider timeout/connection error.
14. Uncertain submission enters `needs_review` and is not resubmitted.
15. Polling transient failure retries without resubmitting.
16. Worker restart recovery.
17. Audio worker does not block Image/Video lanes.
18. Existing Image and Video tests continue to pass.

Run the full existing test suite, not only the new Music3 tests.

## 10. Documentation

Update the repository's existing docs in its established style. Add Music3 API examples to Agent integration documentation and explain that creation is asynchronous.

Document:

- request and response schemas
- status polling
- signed MP3 download
- Andy/104 topology
- configuration variable names
- task timeout and `needs_review` behavior
- distinction between mocked automated tests and future real GPU acceptance

Do not state that real generation passed during this local development task.

## 11. Local development completion criteria

This task is complete when:

- Music3 integration is implemented in the existing API architecture.
- The original workflow is copied byte-for-byte and its hash is verified.
- All new Music3 tests pass.
- The complete existing test suite passes, or any unrelated pre-existing failures are clearly identified.
- Image and Video behavior has no regression in automated tests.
- API and Agent docs are updated.
- A local implementation report lists files changed, tests run, results, known limitations and remaining deployment/real-acceptance steps.

## 12. Strict execution guardrails

Cursor must not:

- modify `multimodal-creative-studio`
- push commits or branches
- deploy to 104 or Andy
- connect to the real Music3 ComfyUI for generation
- edit remote or local production `.env`
- stop/restart any server process
- modify ports 8089, 8189, 8190, 8191
- change Image/Video workflows or their parameters
- download or move model weights
- invent Music3 duration enums or node constraints
- reconstruct or silently normalize the bundled workflow
- claim real GPU acceptance from Mock tests

If the current repository architecture differs from assumptions in this SPEC, inspect it and make the smallest compatible change. Record any necessary deviation in the implementation report rather than performing a broad refactor.
