#!/usr/bin/env python3
"""Classify a safetensors file (HF URL or local path) as LoRA adapter vs full model.

mflux `--lora` only accepts adapter format (keys ending in lora_A/lora_B,
lora_up/lora_down, or lora.up/lora.down). A full fine-tuned model (e.g.
diffusers NF4 checkpoint) has plain weight keys and will fail with
"No LoRA layers were applied". Range-reads only the header, so no big
download is needed for HF URLs.

Usage:
    check_lora.py <hf-url-or-local-path>

Exit codes: 0 = adapter LoRA, 2 = full model / not an adapter, 1 = error.
"""

import json
import struct
import sys
import urllib.request

LORA_SUFFIXES = (
    "lora_A.weight", "lora_B.weight",
    "lora_up.weight", "lora_down.weight",
    "lora.up.weight", "lora.down.weight",
    "lora_a.weight", "lora_b.weight",
)


def read_keys_from_bytes(data: bytes) -> list[str]:
    (n,) = struct.unpack("<Q", data[:8])
    if 8 + n > len(data):
        raise ValueError(
            f"safetensors header needs {n} bytes but only fetched {len(data) - 8}; "
            "increase the range"
        )
    header = json.loads(data[8 : 8 + n])
    return [k for k in header if k != "__metadata__"]


def fetch_keys(url: str) -> list[str]:
    nbytes = 1 << 20  # 1 MiB is plenty for a header
    req = urllib.request.Request(url, headers={"Range": f"bytes=0-{nbytes - 1}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return read_keys_from_bytes(r.read(nbytes))


def fetch_keys_local(path: str) -> list[str]:
    with open(path, "rb") as f:
        (n,) = struct.unpack("<Q", f.read(8))
        header = json.loads(f.read(n))
    return [k for k in header if k != "__metadata__"]


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 1
    arg = sys.argv[1]
    try:
        keys = fetch_keys(arg) if arg.startswith("http") else fetch_keys_local(arg)
    except Exception as e:  # noqa: BLE001 - report and exit 1
        print(f"ERROR: {e}")
        return 1

    lora_keys = [k for k in keys if k.endswith(LORA_SUFFIXES)]
    ratio = len(lora_keys) / len(keys) if keys else 0.0
    print(f"keys: {len(keys)}  lora-format keys: {len(lora_keys)} ({ratio:.0%})")
    for k in keys[:5]:
        print(f"  {k}")

    if ratio >= 0.9:
        print("VERDICT: adapter LoRA — usable with mflux --lora")
        return 0
    print("VERDICT: NOT an adapter — full model weights (or other format).")
    print("  As --model it also needs vae/ + text_encoder/ components;")
    print("  as --lora mflux will apply 0 layers and raise ValueError.")
    return 2


if __name__ == "__main__":
    sys.exit(main())