# Cursor Agent Task — Implement MiniMax Music3 in multimodal-inference-api

You are working in the existing `Garden12138/multimodal-inference-api` repository.

Read these files first:

1. `music3-integration-kit/README.md`
2. `music3-integration-kit/spec/MUSIC3-INTEGRATION-SPEC.md`
3. `music3-integration-kit/reference/WORKFLOW-BASELINE.md`
4. `music3-integration-kit/reference/minimax_music3_t2m_api.json`

Then inspect the repository's current code and working tree before editing.

## Objective

Implement Music3 as a new asynchronous media capability inside the existing `multimodal-inference-api`, reusing its Provider, ComfyUI client, task repository, worker lifecycle, asset storage, authentication and health reporting patterns.

This is a local development task only. Do not deploy, push, or perform real GPU generation.

## Execution plan

### Phase 1 — Inspect and protect the workspace

- Check `git status`, current branch and existing local modifications.
- Do not overwrite, reset, stash, delete or reformat unrelated user changes.
- Inspect the actual current implementations of Provider, Registry, ComfyUI transport, worker/scheduler, DB models/repository, API routers, asset signing/storage, config, app factory and tests.
- Compare the actual repository architecture with the SPEC. Do not blindly assume paths or signatures from prose.
- If a required behavior is already implemented, reuse it rather than duplicating it.

### Phase 2 — Verify and add the workflow

- Calculate SHA-256 of `music3-integration-kit/reference/minimax_music3_t2m_api.json`.
- It must equal:

  `898a1375bd11481ecb5f8a587946a43819646ccb11a9aa1a5f4ba64159b55980`

- Copy the original file byte-for-byte to `workflows/music/t2m_api.json`.
- Verify the destination SHA-256 is identical.
- Never reconstruct or re-serialize the source JSON.
- Implement a workflow preparation function that mutates only:
  - `37:13.inputs.caption`
  - `37:13.inputs.lyrics`
  - `37:13.inputs.max_duration`
  - `37:38.inputs.seed`
  - `35.inputs.filename_prefix`
- Validate required node IDs/classes and fixed baseline values.
- Add a test proving every other node/input remains identical to the source baseline.
- Do not invent a duration whitelist. The source workflow demonstrates `max_duration=60`, but does not prove the complete accepted range.

### Phase 3 — Implement the Music3 provider

- Follow the existing Provider interface and ComfyUI transport conventions.
- Add a Music3 Provider with identity `comfyui_minimax_music3`.
- Use configured `MUSIC_COMFYUI_BASE_URL`.
- Implement `/system_stats`, `/prompt`, `/history/{prompt_id}` and `/view` operations as required by the existing client abstractions.
- Parse output from node `35`, key `audio`.
- Use returned filename/subfolder/type; never guess output names.
- Preserve uncertain-submission safety: if submit outcome is ambiguous, mark `needs_review` and never automatically submit a duplicate.
- Do not add a second HTTP client stack.

### Phase 4 — Implement API, worker and audio assets

- Add `POST /v1/music/generations`.
- Add `GET /v1/music/generations/{task_id}`.
- Use `model=MiniMax-Music3`, `caption`, optional `lyrics`, positive-integer `max_duration`, optional non-negative integer `seed`.
- Reuse the existing task state machine and persistence.
- Add an independent audio worker lane; default concurrency 1.
- Extend registered asset download safely for MP3 (`audio/mpeg`), preserving Image behavior.
- Use existing HMAC signing, expiry and SHA-256 verification.
- If the current DB schema cannot store `audio`, implement only the smallest backward-compatible migration and test old Image/Video rows. Do not create a new database.
- Add Music3 health status without allowing an unavailable Music provider to crash API startup or degrade Image/Video operation.

### Phase 5 — Configuration and docs

Add documented config defaults:

```dotenv
MUSIC_COMFYUI_BASE_URL=http://127.0.0.1:8191
MUSIC_WORKERS=1
MUSIC_POLL_INTERVAL_SECONDS=5
MUSIC_TASK_TIMEOUT_SECONDS=5400
MUSIC_REQUEST_TIMEOUT_SECONDS=120
```

Do not edit any real `.env`. Do not add production IPs to committed runtime defaults unless the existing project's config convention explicitly requires examples; the deployment guide can show `192.168.10.35:8191`.

Update the existing README/API contract/architecture/Agent integration/deployment docs in their current style. Clearly distinguish Mock tests from later real GPU acceptance.

### Phase 6 — Automated tests

- Use only mock ComfyUI transport.
- Never call `192.168.10.35` from tests.
- Never queue a real GPU generation.
- Cover input validation, workflow hash/mutation, provider submit/poll/error, MP3 output discovery/download, signed asset access, timeout, uncertain submission, restart recovery and independent worker lanes.
- Run the full existing test suite and any existing lint/type checks that are already configured.
- Confirm existing Image and Video tests still pass.

### Phase 7 — Local handoff report

Create a concise implementation report containing:

- files added/changed
- architecture and API behavior
- workflow hash verification
- tests and exact results
- any deviations from SPEC
- known limitations
- remaining later-stage tasks: review, Git push, 104 deployment, real GPU acceptance

Mark real GPU acceptance as `PENDING`.

## Hard guardrails

- No Git commit or push.
- No deployment or remote shell.
- No connection to real Andy ComfyUI for generation.
- No modification of `multimodal-creative-studio`.
- No modification of server `.env`.
- No stop/restart/kill of any process.
- No changes to 8089, 8189, 8190, 8191 or the existing 8090 listener configuration.
- No model downloads or model-file moves.
- No changes to Image/Video workflow JSON or generation parameters.
- No broad refactor.
- No invented duration enum or unsupported node constraints.
- No claiming real generation success based on mocks.

If a genuine blocker is found (for example, workflow hash mismatch or an incompatible existing task schema that cannot be safely migrated), stop only that blocked part, explain the evidence and do not work around it by fabricating data. Otherwise complete the implementation end-to-end locally.
