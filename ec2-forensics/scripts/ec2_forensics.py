#!/usr/bin/env python3
"""ec2-forensics — evidence-tagged access/change timeline for one EC2 instance.

Combines EC2 API facts, SSM-gathered inode/metadata + login history, and raw
journal carving (裸盘雕取) into a single Markdown report. Read-only.
"""

import argparse
import base64
import json
import subprocess
import sys
import time


def aws(args: list[str], profile: str | None, region: str) -> str:
    cmd = ["aws"] + args + ["--region", region, "--output", "json"]
    if profile:
        cmd += ["--profile", profile]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"aws {' '.join(args)} failed: {p.stderr.strip()}")
    return p.stdout


def aws_json(args: list[str], profile: str | None, region: str):
    return json.loads(aws(args, profile, region))


# ---------- Layer 1: EC2 API facts ----------

def api_facts(iid: str, profile: str | None, region: str) -> list[str]:
    out = ["## 1. API facts (EC2 API — authoritative)", ""]
    d = aws_json(["ec2", "describe-instances", "--instance-ids", iid], profile, region)
    inst = d["Reservations"][0]["Instances"][0]
    tags = {t["Key"]: t["Value"] for t in inst.get("Tags", [])}
    prof = inst.get("IamInstanceProfile", {}).get("Arn", "(none)")
    sgs = ", ".join(f"{g['GroupId']}({g['GroupName']})" for g in inst.get("SecurityGroups", []))
    out += [
        f"- LaunchTime: `{inst['LaunchTime']}`",
        f"- Type/State: `{inst['InstanceType']}` / `{inst['State']['Name']}`",
        f"- KeyName: `{inst.get('KeyName', '(none)')}`",
        f"- AMI: `{inst['ImageId']}`",
        f"- IamInstanceProfile: `{prof}`",
        f"- SecurityGroups: {sgs or '(none)'}",
        f"- Tags: `{tags or '{}'}`",
    ]

    ud = aws_json(["ec2", "describe-instance-attribute", "--instance-id", iid,
                   "--attribute", "userData"], profile, region)
    udv = ud.get("UserData", {}).get("Value")
    out.append(f"- UserData: {'`%d bytes`' % len(udv) if udv else '`empty / 0 bytes`'}")

    kn = inst.get("KeyName")
    if kn:
        try:
            kp = aws_json(["ec2", "describe-key-pairs", "--key-names", kn], profile, region)
            k = kp["KeyPairs"][0]
            out.append(f"- KeyPair `{kn}` created: `{k.get('CreateTime')}` (id `{k.get('KeyPairId')}`)")
        except RuntimeError:
            pass

    try:
        img = aws_json(["ec2", "describe-images", "--image-ids", inst["ImageId"]], profile, region)
        im = img["Images"][0]
        out.append(f"- AMI owner: `{im['OwnerId']}` public=`{im.get('Public')}` name=`{im.get('Name')}`")
    except (RuntimeError, IndexError, KeyError):
        pass

    out.append("")
    return out


# ---------- Layers 2-4: run one SSM script on the box ----------

REMOTE = r"""
set +e
echo "@@METADATA"
for f in /home/*/.ssh/authorized_keys /root/.ssh/authorized_keys /etc/ssh/sshd_config; do
  [ -e "$f" ] && stat -c '%n  Birth=%w  Modify=%y  Change=%z' "$f" 2>/dev/null
done
echo "@@AUTHKEYS"
for f in /home/*/.ssh/authorized_keys /root/.ssh/authorized_keys; do
  [ -e "$f" ] || continue
  echo "-- $f --"
  while IFS= read -r line; do
    [ -z "$line" ] && continue
    fp=$(printf '%s\n' "$line" | ssh-keygen -lf - 2>/dev/null | awk '{print $2}')
    printf '   %s  %s\n' "${fp:-?}" "$(printf '%s' "$line" | awk '{print $NF}')"
  done < "$f"
done
echo "@@SSHDTUNNEL"
grep -iE '^[[:space:]]*(GatewayPorts|AllowTcpForwarding|PermitTunnel|PermitRootLogin)' /etc/ssh/sshd_config 2>/dev/null
echo "@@CLOUDINIT"
grep -anE 'ssh-|authorized|GatewayPorts|write_files|runcmd' /var/log/cloud-init.log 2>/dev/null | head -30
echo "@@LOGINHIST"
journalctl -u sshd --no-pager -o short-iso 2>/dev/null | grep 'Accepted publickey' \
  | sed -E 's/.*from ([0-9.]+) port [0-9]+ ssh2: ([A-Z0-9]+) (SHA256:[A-Za-z0-9+/]+).*/\1 \2 \3/' \
  | sort | uniq -c | sort -rn
echo "@@JOURNALEARLIEST"
journalctl --no-pager -o short-iso 2>/dev/null | head -1
echo "@@CARVEDLOGINS"
grep -aohE 'Accepted publickey for [a-z0-9_-]+ from [0-9.]+ port [0-9]+ ssh2: [A-Z0-9]+ SHA256:[A-Za-z0-9+/]+' \
  /var/log/journal/*/*.journal 2>/dev/null | sort -u
echo "@@CARVEDKEYWRITES"
grep -acoh 'authorized_keys' /var/log/journal/*/*.journal 2>/dev/null | paste -sd+ - | bc 2>/dev/null
__DEEP__
echo "@@END"
"""

DEEP = r"""
echo "@@DEEPCARVE"
DEV=$(findmnt -no SOURCE / 2>/dev/null | sed -E 's/p?[0-9]+$//')
echo "device=$DEV"
if [ -n "$DEV" ] && [ -b "$DEV" ]; then
  timeout 300 strings -n 12 "$DEV" 2>/dev/null \
    | grep -aoE 'Accepted publickey for [a-z0-9_-]+ from [0-9.]+ port [0-9]+ ssh2: [A-Z0-9]+ SHA256:[A-Za-z0-9+/]+' \
    | sort -u
fi
"""


def run_ssm(iid: str, profile: str | None, region: str, deep: bool) -> str:
    script = REMOTE.replace("__DEEP__", DEEP if deep else "")
    b64 = base64.b64encode(script.encode()).decode()
    remote_cmd = f"echo {b64} | base64 --decode | sudo bash"

    inp = {
        "InstanceIds": [iid],
        "DocumentName": "AWS-RunShellScript",
        "Parameters": {"commands": [remote_cmd]},
        "TimeoutSeconds": 600,
        "Comment": "ec2-forensics timeline",
    }
    import tempfile, os
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
        json.dump(inp, tf)
        path = tf.name
    try:
        send = aws_json(["ssm", "send-command", "--cli-input-json", f"file://{path}"], profile, region)
    finally:
        os.unlink(path)
    cid = send["Command"]["CommandId"]

    for _ in range(120):
        time.sleep(3)
        try:
            inv = aws_json(["ssm", "get-command-invocation",
                            "--command-id", cid, "--instance-id", iid], profile, region)
        except RuntimeError:
            continue
        status = inv["Status"]
        if status in ("Success", "Failed", "Cancelled", "TimedOut"):
            if status != "Success":
                sys.stderr.write(f"[ssm] status={status}\n{inv.get('StandardErrorContent','')}\n")
            return inv.get("StandardOutputContent", "")
    raise RuntimeError("SSM command did not complete in time")


def parse_ssm(raw: str) -> dict[str, str]:
    sections, cur, buf = {}, None, []
    for line in raw.splitlines():
        if line.startswith("@@"):
            if cur is not None:
                sections[cur] = "\n".join(buf).strip()
            cur, buf = line[2:], []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        sections[cur] = "\n".join(buf).strip()
    return sections


def render_ssm(s: dict[str, str], deep: bool) -> list[str]:
    def block(title, key, note=""):
        body = s.get(key, "").strip()
        return [f"### {title}", (f"_{note}_" if note else ""),
                "```", body or "(none)", "```", ""]

    out = ["## 2. Metadata timestamps (SSM, root — inode-level, hard)", ""]
    out += block("authorized_keys / sshd_config timestamps", "METADATA")
    out += block("Current authorized keys (fingerprint → comment)", "AUTHKEYS",
                 "Unknown fingerprints here = live authorized access. Cross-check each.")
    out += block("sshd tunnel / root-login options", "SSHDTUNNEL")
    out += block("cloud-init trace", "CLOUDINIT")

    out += ["## 3. Login history (SSM — journalctl, still-present)", ""]
    out += block("Accepted publickey by source IP + fingerprint (count)", "LOGINHIST",
                 "Only covers logins since the journal-earliest below.")
    out += block("Journal earliest surviving record", "JOURNALEARLIEST",
                 "Anything before this is rotated out of journalctl — see carving.")

    out += ["## 4. Raw journal carving 裸盘雕取 (SSM — recovers rotated fragments)", ""]
    out += block("Carved login fragments (unique)", "CARVEDLOGINS",
                 "Proves PRESENCE, not first-occurrence or completeness. Timestamps unreliable here.")
    out += block("Count of authorized_keys mentions in raw journals", "CARVEDKEYWRITES")
    if deep:
        out += block("Deep block-device carve", "DEEPCARVE",
                     "strings(1) over the raw root device — slow, may be incomplete if overwritten.")
    return out


# ---------- CloudTrail coverage note ----------

def cloudtrail_note(profile: str | None, region: str) -> list[str]:
    out = ["## 5. CloudTrail coverage", ""]
    try:
        d = aws_json(["cloudtrail", "describe-trails"], profile, region)
        trails = d.get("trailList", [])
        if not trails:
            out.append("- No trail in this region — API history (RunInstances/SendCommand) is NOT queryable beyond the 90-day console Event history.")
        for t in trails:
            out.append(f"- Trail `{t['Name']}` → S3 `{t.get('S3BucketName','?')}` multiRegion=`{t.get('IsMultiRegionTrail')}`")
        out.append("- Note: a trail only has data from when it was first enabled. Check the S3 prefix's earliest date before trusting 'no event = didn't happen'.")
    except RuntimeError as e:
        out.append(f"- (could not query CloudTrail: {e})")
    out.append("")
    return out


def main():
    ap = argparse.ArgumentParser(description="EC2 access/change forensic timeline")
    ap.add_argument("--instance-id", required=True)
    ap.add_argument("--region", required=True)
    ap.add_argument("--profile", default=None)
    ap.add_argument("--deep", action="store_true",
                    help="also strings(1) the raw root block device (slow, noisy)")
    args = ap.parse_args()

    report = [f"# EC2 forensic timeline — `{args.instance_id}` ({args.region})", ""]
    report += api_facts(args.instance_id, args.profile, args.region)

    sys.stderr.write("[*] running SSM collection on instance...\n")
    raw = run_ssm(args.instance_id, args.profile, args.region, args.deep)
    report += render_ssm(parse_ssm(raw), args.deep)

    report += cloudtrail_note(args.profile, args.region)

    report += [
        "---",
        "**Confidence key**: API facts + inode timestamps = hard evidence. "
        "journalctl login history = complete only since journal-earliest. "
        "Carved fragments = presence proof only (absence ≠ didn't happen; "
        "'first surviving' ≠ 'first'). Combine all layers before concluding.",
    ]
    print("\n".join(report))


if __name__ == "__main__":
    main()
