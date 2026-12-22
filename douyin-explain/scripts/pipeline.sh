#!/usr/bin/env bash
# pipeline.sh <play_url> <outdir>
#
# Media pipeline for one Douyin video:
#   1. download mp4 (douyinvod.com 403s without Referer: https://www.douyin.com/)
#   2. extract 16k mono wav + sample frames (jpg)
#   3. transcribe with local mlx-whisper -> <outdir>/transcript.txt
# Play URLs expire after a few hours — run this right after capture.sh.
set -euo pipefail

URL="${1:?usage: pipeline.sh <play_url> <outdir>}"
OUT="${2:?usage: pipeline.sh <play_url> <outdir>}"
mkdir -p "$OUT"

UA="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"

curl -sL --fail -H "Referer: https://www.douyin.com/" -H "User-Agent: $UA" "$URL" -o "$OUT/video.mp4"
SZ="$(stat -f%z "$OUT/video.mp4" 2>/dev/null || stat -c%s "$OUT/video.mp4")"
[ "$SZ" -gt 10000 ] || { echo "pipeline.sh: video.mp4 too small ($SZ bytes) — expired URL or 403?" >&2; exit 1; }

# ASR only when there is an audio stream (image-text posts have none)
if ffprobe -v error -select_streams a:0 -show_entries stream=index -of csv=p=0 "$OUT/video.mp4" | grep -q .; then
  ffmpeg -y -loglevel error -i "$OUT/video.mp4" -vn -ac 1 -ar 16000 "$OUT/audio.wav"
  MODEL="$HOME/Models/whisper-large-v3-turbo"
  if [ ! -f "$MODEL/config.json" ]; then
    echo "pipeline.sh: whisper model missing at $MODEL — see SKILL.md 'Dependencies'" >&2
    exit 1
  fi
  mlx_whisper --model "$MODEL" --language zh \
    --output-format txt --output-name transcript --output-dir "$OUT" \
    "$OUT/audio.wav" 2>"$OUT/asr.log"
else
  echo "pipeline.sh: no audio stream (image-text post?) — skipped ASR"
fi

# Sample frames: 1 per 20s. The image2 muxer errors when 0 frames are produced
# (short videos), hence || true + denser fallback — the fallback must succeed.
ffmpeg -y -loglevel error -i "$OUT/video.mp4" -vf "fps=1/20,scale=640:-2" -frames:v 8 "$OUT/frame_%d.jpg" || true
if [ ! -f "$OUT/frame_1.jpg" ]; then
  ffmpeg -y -loglevel error -i "$OUT/video.mp4" -vf "fps=1/4,scale=640:-2" -frames:v 8 "$OUT/frame_%d.jpg"
fi

NLINES="$(wc -l < "$OUT/transcript.txt" 2>/dev/null || echo 0)"
NFRAMES="$(ls "$OUT"/frame_*.jpg 2>/dev/null | wc -l | tr -d ' ')"
echo "PIPELINE_OK mp4=${SZ}B transcript_lines=${NLINES} frames=${NFRAMES}"