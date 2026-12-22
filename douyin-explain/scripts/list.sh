#!/usr/bin/env bash
# list.sh <record|favorite_collection|like|post> <outfile>
#
# Lists the user's Douyin videos on the given profile tab into <outfile>,
# one "<aweme_id>\t<card text>" line per video, in encounter order.
# (Output goes to a FILE, not stdout: the ego runtime sends console.log to
# stderr, so a file keeps the data clean.)
# The tab's own ordering is NOT stable across runs, so this scrolls ~5 screens
# and accumulates unique ids — grep the outfile by keyword to find a video.
# Card text may start with a like-count badge (e.g. "797Claude不准你研究AI了...").
# Needs `dangerouslyDisableSandbox`.
set -euo pipefail

TAB="${1:?usage: list.sh <record|favorite_collection|like|post> <outfile>}"
OUTF="${2:?usage: list.sh <record|favorite_collection|like|post> <outfile>}"
mkdir -p "$(dirname "$OUTF")"
OUTF="$(cd "$(dirname "$OUTF")" && pwd)/$(basename "$OUTF")" # absolute: ego node needs absolute paths

ego-browser nodejs <<EOF
const TAB = "$TAB";
const OUTF = "$OUTF";
const NAME = "douyin-explain";

let task;
const entry = (await listTaskSpaces()).find((s) => s.name === NAME);
if (!entry) task = await createTaskSpace(NAME);
else if (entry.ownership === "user") task = await claimTaskSpace(NAME);
else if (entry.ownership === "agentDelegatedToUser") task = await takeOverTaskSpace(NAME);
else task = await useTaskSpace(NAME);

const page = task.page("p1");
await page.goto("https://www.douyin.com/user/self?showTab=" + TAB);
await page.waitForFunction(
  () => document.querySelectorAll('a[href*="/video/"]').length > 2,
  undefined, { timeout: 20000 });

// accumulate unique ids across scrolls (page-order alone is unreliable)
await page.evaluate(() => {
  window.__acc = {};
  window.__order = [];
  window.__collect = () => {
    for (const a of document.querySelectorAll('a[href*="/video/"]')) {
      const m = a.href.match(/\/video\/(\d+)/);
      if (!m || m[1] in window.__acc) continue;
      window.__acc[m[1]] = (a.textContent || "").replace(/\s+/g, " ").trim().slice(0, 90);
      window.__order.push(m[1]);
    }
  };
  window.__collect();
});

await page.mouse.move(600, 400, { label: "hover the video list" });
for (let i = 0; i < 5; i++) {
  await page.mouse.wheel(0, 4000, { label: "scroll the video list" });
  await new Promise((r) => setTimeout(r, 1200));
  await page.evaluate(() => window.__collect());
}

const lines = await page.evaluate(() =>
  window.__order.map((id) => id + "\t" + window.__acc[id]));
const { writeFileSync } = await import("node:fs");
writeFileSync(OUTF, lines.length ? lines.join("\n") + "\n" : "");
EOF

[ -f "$OUTF" ] || { echo "list.sh: outfile missing after ego round" >&2; exit 1; }
echo "WROTE $OUTF ($(wc -l < "$OUTF" | tr -d ' ') lines)"