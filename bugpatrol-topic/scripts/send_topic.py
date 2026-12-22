#!/usr/bin/env python3
"""Post one BugPatrol topic (root message) as the current Lark user.

Usage:
  send_topic.py --group "fived · main" --text-file topic.txt
  send_topic.py --chat-id oc_xxx --text "..." --no-verify
  send_topic.py --group "fived · feature-x" --text-file - --dry-run

Exit codes: 0 ok, 2 usage/resolve error, 3 lark-cli/auth error, 4 send error,
5 issue not observed (message was still sent — check the group).
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import time


def die(code, msg):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def lark_cli():
    path = shutil.which("lark-cli")
    if not path:
        die(2, "lark-cli not found in PATH")
    return path


def list_user_chats():
    """All chats visible to the user (~500; --page-all prints status lines)."""
    proc = run([lark_cli(), "api", "GET", "/open-apis/im/v1/chats",
                "--params", json.dumps({"page_size": 100}),
                "--as", "user", "--page-all"])
    raw = proc.stdout
    start = raw.find("{")
    if proc.returncode != 0 or start < 0:
        die(3, f"chat list failed: {proc.stderr.strip() or raw[:300]}")
    try:
        payload = json.loads(raw[start:])
    except json.JSONDecodeError:
        die(3, f"chat list returned non-JSON: {raw[start:start + 300]}")
    if payload.get("code") != 0:
        die(3, f"chat list failed: code={payload.get('code')} "
               f"msg={payload.get('msg')} — run `lark-cli auth login` as user")
    return (payload.get("data") or {}).get("items") or []


def resolve_chat(group):
    """Resolve an exact group name to a chat object using user identity."""
    chats = list_user_chats()
    exact = [c for c in chats if c.get("name") == group]
    if not exact:
        branch = group.split("·")[-1].strip()
        similar = sorted({c.get("name", "") for c in chats
                          if branch and branch in c.get("name", "")})
        die(2, f'no group named exactly "{group}". '
               f'Visible matches for "{branch}": {similar or "none"} '
               f'(user must be a member)')
    if len(exact) > 1:
        ids = [c.get("chat_id") for c in exact]
        die(2, f'group name "{group}" is ambiguous: {ids}; pass --chat-id')
    return exact[0]


def make_payload(chat_id, text):
    return {
        "receive_id": chat_id,
        "msg_type": "text",
        "content": json.dumps({"text": text}, ensure_ascii=False),
    }


def send(chat_id, payload):
    proc = run([
        lark_cli(), "api", "POST", "/open-apis/im/v1/messages",
        "--params", json.dumps({"receive_id_type": "chat_id"}),
        "--data", json.dumps(payload, ensure_ascii=False),
        "--as", "user",
    ])
    raw = proc.stdout.strip()
    if not raw:
        die(4, f"no output from lark-cli api (stderr: {proc.stderr.strip()})")
    try:
        result = json.loads(raw)
    except json.JSONDecodeError:
        die(4, f"non-JSON response: {raw[:300]}")
    if result.get("code") != 0:
        die(4, f"send failed: code={result.get('code')} msg={result.get('msg')}")
    data = result.get("data") or {}
    return data.get("message_id"), data.get("thread_id")


def issue_key(text):
    """First line, whitespace-collapsed, trimmed — matches the issue title."""
    first = next((line for line in text.splitlines() if line.strip()), "")
    return re.sub(r"\s+", " ", first).strip()[:30]


def wait_for_issue(repo, key, timeout):
    deadline = time.time() + timeout
    while time.time() < deadline:
        proc = run(["gh", "issue", "list", "--repo", repo, "--state", "all",
                    "--limit", "10", "--json", "number,title,url,createdAt"])
        if proc.returncode == 0:
            try:
                issues = json.loads(proc.stdout)
            except json.JSONDecodeError:
                issues = []
            for issue in issues:
                if key and key in issue.get("title", ""):
                    return issue
        time.sleep(5)
    return None


def main():
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--text-file", help="path to the topic text ('-' for stdin)")
    src.add_argument("--text", help="inline topic text")
    dst = ap.add_mutually_exclusive_group(required=True)
    dst.add_argument("--group", help='exact group name, e.g. "fived · main"')
    dst.add_argument("--chat-id", help="chat id (only if verified today)")
    ap.add_argument("--repo", default="TheCloverLab/fived",
                    help="GitHub repo to watch for the created issue")
    ap.add_argument("--verify-timeout", type=int, default=90)
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if args.text_file:
        text = sys.stdin.read() if args.text_file == "-" else open(
            args.text_file, encoding="utf-8").read()
    else:
        text = args.text
    text = text.strip()
    if not text:
        die(2, "topic text is empty")

    if args.chat_id:
        chat = {"chat_id": args.chat_id, "name": "(by id)", "chat_mode": "?"}
    else:
        chat = resolve_chat(args.group)

    payload = make_payload(chat["chat_id"], text)
    summary = {"group": chat.get("name"), "chat_id": chat["chat_id"],
               "chat_mode": chat.get("chat_mode")}

    if args.dry_run:
        summary.update(dry_run=True, payload_bytes=len(json.dumps(payload)))
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return

    message_id, thread_id = send(chat["chat_id"], payload)
    summary.update(message_id=message_id, thread_id=thread_id)

    if not args.no_verify:
        issue = wait_for_issue(args.repo, issue_key(text), args.verify_timeout)
        if issue:
            summary["issue"] = issue
        else:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            die(5, f"message sent but no matching issue in {args.repo} "
                   f"within {args.verify_timeout}s; check the group for a reply")

    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
