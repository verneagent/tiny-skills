---
name: douyin-explain
description: Douyin video explainer. Given a share link, aweme id, "刚看过的那条" (watch history), or a favorited/liked video, captures the detail JSON through the logged-in ego-browser session, transcribes the audio locally with mlx-whisper, and writes an AI 解说 (explainer). Trigger when the user says /douyin-explain, 抖音, douyin, 解说这个视频, 讲解一下, 帮我看看这个视频, pastes a v.douyin.com share link, or points at 刚看过的 / 收藏的视频 and wants a summary or explainer.
---

# douyin-explain — 抖音视频解说

Pipeline: **resolve video → capture detail JSON → download + ASR transcript → compose 解说**.
All browser work goes through the user's logged-in ego-browser session (no API key, no yt-dlp).

Run every `ego-browser`-touching command with `dangerouslyDisableSandbox: true` (the CLI talks to the ego lite app outside the sandbox).

## Dependencies (one-time, verify first)

```bash
command -v ego-browser && command -v mlx_whisper && command -v ffmpeg && command -v ffprobe \
  && test -f "$HOME/Models/whisper-large-v3-turbo/config.json" && echo DEPS_OK
```

- `ego-browser` logged into Douyin — if the session looks logged out, `task.handOff()` and ask the user.
- `mlx_whisper` via `pipx install mlx-whisper` (plain `pip3` hits PEP 668).
- Whisper model at `~/Models/whisper-large-v3-turbo/` — fetch via hf-mirror (HF CLI breaks on the mirror, use aria2c):

```bash
mkdir -p "$HOME/Models/whisper-large-v3-turbo" && cd "$HOME/Models/whisper-large-v3-turbo"
aria2c -x8 https://hf-mirror.com/mlx-community/whisper-large-v3-turbo/resolve/main/config.json
aria2c -x8 https://hf-mirror.com/mlx-community/whisper-large-v3-turbo/resolve/main/weights.safetensors
# if mlx_whisper later complains about a missing vocabulary/tokenizer file, pull the
# remaining files from the same hf-mirror resolve/main/ URLs
```

## Step 1 — resolve the input

| User says | aweme id |
|---|---|
| share link `v.douyin.com/xxx` or `www.douyin.com/video/<id>` | pass as-is; `capture.sh` resolves it |
| bare id | pass as-is |
| "刚看过的那条" / 最近看的 | `bash scripts/list.sh record "$WORK/record.txt"` |
| 收藏的视频 | `bash scripts/list.sh favorite_collection "$WORK/fav.txt"` |
| 点赞的 | `bash scripts/list.sh like "$WORK/like.txt"` |
| 自己发布的 | `bash scripts/list.sh post "$WORK/post.txt"` |

`list.sh` writes one `<id>\t<card text>` line per video into the outfile (card text may start with a like-count badge). It scrolls ~5 screens and accumulates unique ids — **the tab's own ordering is not stable across runs**, so never trust position; grep by keyword instead:

```bash
grep "傅盛" "$WORK/record.txt"   # → <id>\t<title>, feed the id to capture.sh
```

For "那条视频" with several matches, show the titles and let the user pick. If the user gave a topic ("傅盛那条"), grep the id out directly. If a video is in neither record nor favorites, try `like`.

## Step 2 — capture detail JSON

```bash
WORK="${TMPDIR:-/tmp}/douyin-<id>"
bash scripts/capture.sh "<id|url>" "$WORK"   # dangerouslyDisableSandbox: true
```

Writes `$WORK/detail.json`: `id, desc, author, duration_ms, stats{digg,comment,share,collect}, play_url, download_url, subtitle_urls[]`. Prints a `CAPTURED ...` summary line.

Why the interceptor dance: the detail API (`/aweme/v1/web/aweme/detail/`) requires a page-computed signature (a_bogus), so re-fetching a captured URL returns an HTML shell. `capture.sh` installs a fetch/XHR interceptor, SPA-navigates via `pushState` + `PopStateEvent`, and reads the real JSON off the wire. It retries the navigation once in case the router wasn't hydrated.

## Step 3 — media + transcript

```bash
PLAY_URL="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["play_url"])' "$WORK/detail.json")"
bash scripts/pipeline.sh "$PLAY_URL" "$WORK"
```

Produces `$WORK/video.mp4`, `audio.wav`, `frame_*.jpg`, and `transcript.txt` (mlx-whisper, Chinese). Prints `PIPELINE_OK ...`.

- If `detail.json` has `subtitle_urls`, prefer them: `curl -sL -H "Referer: https://www.douyin.com/" "<sub_url>" -o "$WORK/captions.srt"` and use that as the transcript instead of ASR. On short videos captions are usually absent (the 字幕 button exists but is hidden 0×0 and no subtitle XHR ever fires) — ASR is the reliable path.
- Play URLs **expire in hours** — run capture + pipeline back to back, never reuse an old `detail.json`'s URL.
- douyinvod.com 403s without `Referer: https://www.douyin.com/` (pipeline.sh sets it).
- Image-text posts (图文) have no audio → pipeline skips ASR; explain from `desc` + frames.

## Step 4 — compose the 解说

Read `$WORK/detail.json` + `$WORK/transcript.txt`, then write:

1. **一句话概括** — what the video is, in one line.
2. **内容要点** — 3–5 bullets of what was actually said (ground them in the transcript, not the hashtag-stuffed `desc`).
3. **解说/观点** — your take: context, why it matters, who should care. Match the user's requested angle if they gave one (风格: 犀利/通俗/学术...).
4. Optional: quote 1–2 memorable lines (marked as ASR-verbatim).

ASR hygiene: whisper-large-v3-turbo makes homophone errors on brand names — fix them silently in the 要点 (e.g. Antropic→Anthropic, Opas→Opus, 引用达→英伟达), keep verbatim only inside quotes.

Optionally describe frames with `nemo-vision "$WORK/frame_1.jpg" "..."` — but the Aliyun backend has failed with **Arrearage** before; if it 400s, skip frames and don't block the 解说.

Report in Lark format: title/author/stats header, then the 解说; put the full transcript in a ```fold``` when it's long.

## Pitfalls (learned the hard way)

- **yt-dlp doesn't work here** — 403 on the detail API and "Fresh cookies needed" on share links; `--cookies-from-browser` for ego lite hangs. Don't retry it; the interceptor approach is the way.
- `iesdouyin` legacy `iteminfo` API is dead (`encrypt_data_miss`).
- `window._ROUTER_DATA` / `RENDER_DATA` don't carry the detail — interceptor + pushState does.
- ego task space name is `douyin-explain`; scripts claim/take over it across rounds. Finish with `task.finish({ keep: [] })` when the goal is done.
- `$TMPDIR` differs between sandboxed and sandbox-off shells — always resolve absolute paths inside the script (capture.sh does `cd && pwd`).
- `npx skills find` needs `npm_config_cache="$TMPDIR/npmcache"` on this machine (root-owned npm cache).
- **Short share links** (`v.douyin.com/xxx`): `capture.sh` resolves them via `curl -sIL` redirect-following. If Douyin serves a JS-redirect page instead of a 302, the script errors with the effective URL — fall back to `page.goto(<short link>)` in ego and read the final `/video/<id>` URL from `task.tabs()`.
- The ego node runtime rejects `require()` alongside top-level await — use `await import("node:fs")`.