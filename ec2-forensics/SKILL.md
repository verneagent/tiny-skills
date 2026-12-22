---
name: ec2-forensics
description: Reconstruct an access/change timeline for an EC2 instance — who created it, which SSH keys are authorized, when they logged in, and recover rotated/deleted log fragments via raw journal carving. Use when investigating a suspicious or unfamiliar EC2 instance, a possible unauthorized SSH key, or "谁创建了这台机器 / 谁登录过 / 这个 key 什么时候加的 / 访问记录 / 取证".
allowed-tools: Bash
---

# ec2-forensics

Build an evidence-tagged timeline for one EC2 instance by combining four layers:

1. **API facts** (EC2 API) — launch time, keypair, AMI owner, UserData, tags, IAM profile, security groups. Authoritative, clean.
2. **Metadata timestamps** (via SSM, root) — inode Birth/Modify/Change of `authorized_keys` & `sshd_config`, current authorized keys per user (with fingerprints), tunnel-related sshd options, cloud-init trace.
3. **Login history** (via SSM) — `journalctl` `Accepted publickey` aggregated by fingerprint → source IPs + frequency.
4. **Raw journal carving** (via SSM, root) — `grep -a` over the binary `.journal` files (and optionally the raw block device) to recover login/key-write fragments that were rotated or vacuumed out of `journalctl`. This is the "裸盘雕取" layer: deleted bytes stay on disk until overwritten, so carving extends history past the rotation cutoff — but only for bytes not yet overwritten, and fragments are unordered.

Each output row is tagged with its source layer so the analyst can judge confidence: API/inode facts are hard; carved fragments prove *presence*, not *completeness* (absence ≠ didn't happen; "first surviving login" ≠ "first login").

## Requirements

- `aws` CLI with a profile that can read EC2 + run SSM `SendCommand` on the target.
- Target instance must be **SSM-managed** (has SSM agent + an instance profile registered). No SSH needed.

## Usage

```bash
python3 SKILL_DIR/scripts/ec2_forensics.py \
  --instance-id i-0123456789abcdef0 \
  --region ap-east-1 \
  [--profile dev] \
  [--deep]        # also strings(1) the raw root block device — slow & noisy, recovers more
```

Replace `SKILL_DIR` with the resolved skill directory path.

The script prints a Markdown report with the four sections above plus a CloudTrail-coverage note (whether a trail exists and its earliest data — so you know if `RunInstances`/`SendCommand` history is even queryable).

## Notes

- `--deep` runs `strings` over the whole root device; on a large/long-running EBS this is slow and yields lots of binary noise. Default (journal-file carving) is fast and usually enough.
- Carved login fragments give source IP + key fingerprint + port; exact timestamps are only reliable for the still-present (`journalctl`) portion.
- Read-only: the script never writes to the instance. Removing a rogue key is a separate, explicit action.
