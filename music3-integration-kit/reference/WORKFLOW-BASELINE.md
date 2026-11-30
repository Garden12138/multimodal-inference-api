# Verified Music3 Workflow Baseline

## Source file

`minimax_music3_t2m_api.json`

Source: user-provided uploaded ComfyUI API Format workflow, included in this kit without edits.

SHA-256:

```text
898a1375bd11481ecb5f8a587946a43819646ccb11a9aa1a5f4ba64159b55980
```

Size: 6,062 bytes.

## Workflow facts

| Item | Verified value |
|---|---|
| Text encode node | `37:13` / `MiniMaxMusic3TextEncode` |
| Seed node | `37:38` / `SeedNode` |
| Sampler | `37:9` / `KSampler` |
| Tiled decoder | `37:42` / `VAEDecodeAudioTiled` |
| Decode switch | `37:43` / `ComfySwitchNode`, switch `true` |
| Save node | `35` / `SaveAudioAdvanced` |
| Duration example | `37:13.inputs.max_duration = 60` |
| CFG | `1.7` |
| Top K | `50` |
| Steps | `30` |
| Sampler | `euler` |
| Scheduler | `simple` |
| Denoise | `1` |
| Tile size | `1536` |
| Overlap | `64` |
| Output format | `mp3` |
| Output quality | `V0` |
| Baseline output prefix | `audio/audio_minimax_music3` |

## Model filenames

- `minimax_music3_dit_int8_convrot.safetensors`
- `minimax_music3_text_encoder_pruned_int8_convrot.safetensors`
- `minimax_music3_dav.safetensors`

## Data flow

- Caption and lyrics are direct inputs to node `37:13`.
- Seed is connected from node `37:38` into node `37:13`, and the sampler also uses the same seed node.
- Duration is supplied to `37:13.inputs.max_duration`; node `37:15.inputs.seconds` is connected to output index 1 from node `37:13`.
- Node `37:43` selects the tiled decoder `37:42` when `switch=true`.
- Save node `35` reads audio from `37:43` and writes MP3 V0.
- ComfyUI history output is expected under node `35`, key `audio`; the provider must use the actual filename/subfolder/type returned by history.

## Runtime observations

- The user's 104 host successfully fetched `http://192.168.10.35:8191/system_stats` and `/queue` with `curl --noproxy '*'`.
- At the time of the check, ComfyUI reported version `0.33.0`, Python `3.11.18`, PyTorch `2.7.1+cu118`, and an RTX 2080 Ti 22GB.
- Historical logs included generation execution times `365.68 seconds` and `00:24:45`. They are observations only; do not turn them into performance guarantees or fixed timeout assertions.

## Do not infer

- Do not infer that the only supported durations are 15, 30 and 60 seconds.
- Do not infer a max-duration ceiling from the one workflow example.
- Do not alter model, sampler, CFG, steps, decoder, tiling, or MP3 quality values.
- Do not assume a generated filename suffix or output sequence number.
