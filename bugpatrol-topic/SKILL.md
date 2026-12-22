---
name: bugpatrol-topic
description: "Post a BugPatrol topic (root message) into a Lark topic group as the current user, so BugPatrol turns it into a GitHub issue. Supports the main-branch group and any feature-branch group. Use when asked to 发 topic / 报 bug / 提 issue to BugPatrol, fived · main, fived · <branch>, or a BugPatrol bug group."
allowed-tools: Bash, Read, Write
---

# BugPatrol topic

One root message in a BugPatrol topic group = one new topic = one GitHub issue
(~25 s via the watcher webhook). Replies inside the topic are merged into the
same issue body, so **send exactly one root message**.

## Which group

Groups are named `"<repo> · <branch>"` with U+00B7 surrounded by spaces.
The group's branch decides which branch BugPatrol triages against.

| Target | Group name |
|---|---|
| Main branch (default) | `fived · main` = `oc_91575ce4fdfa88ae0e110f04f61bc53a` |
| Feature branch | `fived · feature-xxx` (discover by exact name) |
| Weaver main | `weaver · main` (discover) |
| Email intake | **never post manually** (`oc_8ac023afccc18f7cad5c08056c68021a`) |

Rules:
- Branch-scoped bug → post to that branch's group, not main.
- Match the name **exactly** (`fived · feature-x`). Never substring/prefix
  match — one app serves several repos and a bare branch name collides.
- The skill's script resolves the chat_id from the name at runtime and refuses
  ambiguous matches. Prefer the name over a stale hardcoded id.
- Feature-branch groups are created by `bugpatrol-feature-topic.yml` when the
  `feature-*` branch is created. If the group does not exist, post to
  `fived · main` instead of creating a group by hand.

## Identity

Must be **the user** (`--as user`), not a bot:
- BugPatrol's watcher skips messages sent by its own bot.
- The issue then carries the reporter's identity and can @ them in triage.

The lark-cli app (`cli_a905...`, lark-suite/Nemo) is not a bot member of the
fived groups — that is fine. User identity only needs the user to be a group
member plus `im:message.send_as_user`.

## Step 1 — check the user token

```bash
lark-cli auth status
```

Proceed only if all are true (otherwise run step 2):
- `"identity": "user"`
- `"tokenStatus": "valid"`
- `scope` contains `im:message.send_as_user`

Token lifetime is ~2 h; lark-cli auto-refreshes while the refresh token
(7 days) is valid. Expired → step 2.

## Step 2 — device authorization (only if needed)

```bash
lark-cli auth login --no-wait --json --scope "im:message.send_as_user im:message"
```

1. Send the returned `verification_url` to the user as a **bare URL on its own
   line** (clickable in Lark). The device code expires in **10 minutes**.
2. Immediately start the poll **detached** — Nemo sessions rotate between
   turns, so a foreground/`run_in_background` poll can be killed:

```bash
cat > /tmp/claude-501/lark-user-login.sh <<'EOF'
#!/bin/sh
$(command -v lark-cli) auth login --device-code '<DEVICE_CODE>'
echo "exit=$?" > /tmp/claude-501/lark-user-login.exit
EOF
chmod +x /tmp/claude-501/lark-user-login.sh
rm -f /tmp/claude-501/lark-user-login.exit
nohup sh /tmp/claude-501/lark-user-login.sh > /tmp/claude-501/lark-user-login.log 2>&1 & disown
```

Run that with `dangerouslyDisableSandbox: true` (lark-cli writes `~/.lark-cli`).

3. Success = `/tmp/claude-501/lark-user-login.exit` contains `exit=0`. A log
   line `Authorization timed out` means the 10 minutes elapsed → go back to
   step 2 with a fresh code. Never assume "用户说授权了" without checking the
   sentinel.

## Step 3 — write the topic text

One message, plain text, mobile-friendly. Template:

```
【平台】一句话结论

现象
- 版本 / 机型 / 系统 / 网络环境
- 实际报错原文、出现频率、影响范围

复现
1. ...

已确认
- 已经核实的事实（版本、代码路径、Sentry/日志证据）

疑似原因
1. ...

期望
- 可执行的修复方向与验收标准（细节可指向仓库文档）

需要确认
- 仍需用户/现场确认的信息
```

Keep the first line short — it becomes the issue title (`[Lark] <text>`).
Screenshots/videos can be added as replies in the topic afterwards; they merge
into the same issue.

## Step 4 — send

```bash
python3 scripts/send_topic.py \
  --group "fived · main" \
  --text-file /tmp/bugpatrol-topic.txt \
  --repo TheCloverLab/fived
```

- `--chat-id` skips name resolution (only when the id was verified today).
- `--dry-run` resolves the group and prints the payload without sending.
- The script prints `message_id`, `thread_id`, and (unless `--no-verify`) the
  created issue number/URL.

## Gotchas (verified 2026-11-02)

- **`--data @file` is NOT supported by lark-cli 1.0.0** (it parses the literal
  `@path` and fails with `--data invalid format`). Pass the JSON inline; the
  script does that via `subprocess`, no shell quoting.
- `lark-cli im +messages-send` is **bot-only and unsuitable** for this flow.
  Use `lark-cli api POST /open-apis/im/v1/messages --as user`.
- Group listing (`GET /im/v1/chats --as user --page-all`) returns `chat_mode:
  "topic"`; `+chat-search` reports the same groups as `"THREAD"`. Do not assert
  on that string — just check the name.
- `gh` must run with `dangerouslyDisableSandbox: true` on this machine
  (keychain TLS error otherwise).
- Issue creation is ~25 s after send. If nothing appears in 90 s, open the
  group: BugPatrol may have replied with a rejection reason (e.g. group not
  adopted because the branch is no longer live), or that group's watcher is
  not running (the sandbox group has been idle). The message is still sent —
  the script exits 5 rather than pretending success.
- A feature group whose branch was deleted stops being watched. Posting there
  creates a topic but no issue — use `fived · main`.

## Files

- `scripts/send_topic.py` — resolve group, send as user, optionally wait for
  the GitHub issue.
