---
name: genimg
description: Generate or edit images. Two backends — (1) local/offline/free via MFlux CLI + FLUX.1-schnell on Apple Silicon (no API key), (2) OpenAI-compatible image generation APIs or Google Gemini. Supports text-to-image (文生图) and image-to-image (图生图). Trigger when the user says /genimg, or mentions 文生图, 图生图, AI生图, 画图, 本地生图, 本地画图, mflux, FLUX, schnell, generate image, image generation, or wants to create/transform images.
---

# genimg — Image Generation

Text-to-image and image-to-image, either **locally** (MFlux + FLUX.1-schnell, free/offline) or via **API** (OpenAI-compatible or Google Gemini).

## Pick a backend

| Need | Backend |
|---|---|
| No API key / offline / free / private / "本地生图" / "mflux" / "FLUX" | **Local MFlux** (see below) |
| Chinese text in image, best quality, or user explicitly wants Gemini/Volcengine/OpenAI | **API** (`scripts/generate.py`, needs `~/.genimg/config.json`) |
| `~/.genimg/config.json` missing | **Local MFlux** (works out of the box) |



## Usage

```
/genimg <prompt>                     # text-to-image
/genimg <image_path> <prompt>        # image-to-image
/genimg init                         # interactive setup wizard (API backend)
```

## Local backend — MFlux + FLUX.1-schnell (Apple Silicon)

Installed on this machine: `mflux` v0.25.0 (`uv tool`, binaries in `~/.local/bin/`), and the weights
`mflux-community/flux-1-schnell-mflux-q4` are already downloaded in the Hugging Face cache
(`~/.cache/huggingface/hub/models--mflux-community--flux-1-schnell-mflux-q4`). Apache 2.0.

Text-to-image:

```bash
mflux-generate --model schnell -q 4 \
  --prompt "<prompt>" \
  --output "<output_path>"
```

Image-to-image (`--image` takes a path plus optional strength 0–1, default 0.4):

```bash
mflux-generate --model schnell -q 4 \
  --image "<input_image>" 0.6 \
  --prompt "<prompt>" \
  --output "<output_path>"
```

Options and facts (verified):

- **Always pass `-q 4`.** It maps to the cached `flux-1-schnell-mflux-q4` repo. Without `-q`, mflux auto-picks a quant level from Mac RAM and may try to download another repo.
- Defaults: `1024x1024`, 4 steps. `--steps 2` also works and is faster; `--width`/`--height` for custom size (multiples of 16), `--seed N` for reproducibility.
- Speed/memory on this Mac: 512×512 @ 2 steps ≈ 3 s, peak ~10.5 GB; 1024×1024 @ 4 steps ≈ 14 s, peak ~19 GB. Use `--low-ram` or `--vae-tiling` if memory is tight.
- FLUX.1-schnell has no guidance embedder, so `--guidance` is a no-op.
- **Must run outside the Bash sandbox** (call Bash with `dangerouslyDisableSandbox: true`). Inside the sandbox MLX fails with `ImportError: [metal::load_device] No Metal device available`.
- Cached: `flux-1-schnell-mflux-q4` (fast path) **and** the bf16 `black-forest-labs/FLUX.1-schnell` (fetched once by `--lora` baking, ~24 GB+). Other `mflux-generate-*` families (flux2, qwen-image, z-image, fibo, …) exist in the CLI but will download multi-GB weights on first use.
- oMLX (`~/.omlx`) **cannot** run image models — it's an LLM/VLM/embedding server only. Do not try to serve FLUX there.

### NSFW / uncensored LoRA recipes (verified 2026-12-21)

- **`--lora` changes the whole pipeline**: mflux skips the cached q4 repo, loads the full **bf16** FLUX.1-schnell, bakes the LoRA in, then quantizes. First run takes minutes; peak memory ~32 GB (vs ~19 GB plain q4). Everything is cached afterwards — later runs are fast.
- **Multi-file repos**: pass the collection format `--lora "org/repo:file.safetensors"`.
- **Pre-flight before trusting a repo name**: `scripts/check_lora.py <hf-url-or-local-path>` range-reads only the safetensors header (no big download) and prints an adapter-vs-full-model verdict. Exit 0 = adapter LoRA, exit 2 = not an adapter.
- **Works**: `lustlyai/Flux_Lustly.ai_Uncensored_nsfw_v1:flux_lustly-ai_v1.safetensors` — 344 MB, diffusers `lora_A/lora_B` format, all 988 keys applied on schnell, repo ships schnell sample images.
- **Dead end**: `mlgawd/nsfw_lora_schnell` — despite the name it is a *full* NF4 diffusers transformer (no vae/text_encoder components). Fails as `--lora` (0 layers applied → `ValueError`) and as `--model <repo>` (`FileNotFoundError` on `vae/`). Don't retry without assembling a full component dir by hand.

```bash
mflux-generate --model schnell -q 4 \
  --lora "lustlyai/Flux_Lustly.ai_Uncensored_nsfw_v1:flux_lustly-ai_v1.safetensors" \
  --prompt "<prompt>" \
  --output "<output_path>"
```

## Setup (API backend)

If `~/.genimg/config.json` doesn't exist, the script will print a friendly error with the expected format and suggest running `/genimg init`.

### `/genimg init` — Interactive Setup

When the user runs `/genimg init`, walk them through creating or updating `~/.genimg/config.json`:

1. **Ask for provider type** — `gemini` or `openai` (OpenAI-compatible)
2. **For Gemini:**
   - Ask for API key (starts with `AIza`)
   - Ask for model (default: `gemini-2.5-flash-image`)
3. **For OpenAI-compatible:**
   - Ask for provider name (e.g. "volcengine", "openai", "together")
   - Ask for base URL
   - Ask for API key
   - Ask for model name
   - Ask for default size (e.g. `2048x2048`, `1024x1024`)
4. **Write config** to `~/.genimg/config.json`, setting this as `default_provider`

If a config already exists, show current providers and offer to add a new one or update an existing one.

## Config

Provider settings live in `~/.genimg/config.json`. Structure:

```json
{
  "providers": {
    "gemini": {
      "type": "gemini",
      "api_key": "AIza...",
      "model": "gemini-2.5-flash-image"
    },
    "volcengine": {
      "base_url": "https://ark.cn-beijing.volces.com/api/v3",
      "api_key": "sk-...",
      "model": "doubao-seedream-3-0-t2i-250415",
      "default_size": "2048x2048"
    }
  },
  "default_provider": "gemini"
}
```

### Gemini provider fields

- `type`: must be `"gemini"` — this is how the script distinguishes Gemini from OpenAI-compatible
- `api_key`: Google AI API key (starts with `AIza`)
- `model`: Gemini model with image generation support. Available models:
  - `gemini-2.5-flash-image` (recommended)
  - `gemini-3-pro-image-preview`
  - `gemini-3.1-flash-image-preview`
- `base_url`: optional, defaults to `https://generativelanguage.googleapis.com`

### OpenAI-compatible provider fields

- `base_url`: API endpoint
- `api_key`: API key
- `model`: model name
- `default_size`: image size (must be valid for the provider/model)

To add a new provider, just add an entry to `providers`. To switch default, change `default_provider`.

## Running

```bash
python3 <skill-path>/scripts/generate.py \
  --prompt "<prompt>" \
  --output "<output_path>" \
  [--provider "<provider_name>"] \
  [--image "<input_image_path>"] \
  [--size "2048x2048"]
```

- `--provider`: optional, defaults to `default_provider` in config
- `--image`: enables img2img mode (both Gemini and OpenAI-compatible)
- `--size`: override the provider's default size (OpenAI-compatible only; ignored for Gemini)

## Workflow

1. Pick a short descriptive filename (English, kebab-case, `.png`)
2. Local backend: run `mflux-generate` (outside sandbox); API backend: run `scripts/generate.py`
3. Verify the command exited 0 and the output file exists
4. Show the result to the user (Read tool; in Nemo/Lark use `nemo-send image <path>`)
