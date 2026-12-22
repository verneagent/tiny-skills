#!/usr/bin/env bash
# capture.sh <aweme-id | douyin video url | v.douyin.com share url> <outdir>
#
# Fetches the aweme detail JSON through the logged-in ego-browser Douyin session
# (fetch/XHR interceptor + SPA pushState navigation — the detail API needs a
# page-computed signature, so re-fetching a captured URL returns an HTML shell).
# Writes <outdir>/detail.json and prints a summary. Needs `dangerouslyDisableSandbox`.
set -euo pipefail

ARG="${1:?usage: capture.sh <id|url> <outdir>}"
OUTDIR="${2:?usage: capture.sh <id|url> <outdir>}"
mkdir -p "$OUTDIR"
OUT="$(cd "$OUTDIR" && pwd)" # absolute: the ego node runtime needs absolute paths

UA="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"

ID="$ARG"
if [[ ! "$ID" =~ ^[0-9]+$ ]]; then
  if [[ "$ID" =~ /video/([0-9]+) ]]; then
    ID="${BASH_REMATCH[1]}"
  else
    # short share link: follow redirects to find the video id
    RES="$(curl -sIL -o /dev/null -w '%{url_effective}' -A "$UA" "$ARG" || true)"
    if [[ "$RES" =~ /video/([0-9]+) ]]; then
      ID="${BASH_REMATCH[1]}"
    else
      echo "capture.sh: cannot resolve aweme id from '$ARG' (effective url: $RES)" >&2
      exit 1
    fi
  fi
fi

ego-browser nodejs <<EOF
const ID = "$ID";
const OUT = "$OUT";
const NAME = "douyin-explain";

let task;
const entry = (await listTaskSpaces()).find((s) => s.name === NAME);
if (!entry) task = await createTaskSpace(NAME);
else if (entry.ownership === "user") task = await claimTaskSpace(NAME);
else if (entry.ownership === "agentDelegatedToUser") task = await takeOverTaskSpace(NAME);
else task = await useTaskSpace(NAME);

const page = task.page("p1");
// known-good base page for SPA navigation (same router as the feed)
await page.goto("https://www.douyin.com/user/self?showTab=record");

// capture fetch/XHR responses whose URL looks like the detail/subtitle API
await page.evaluate(() => {
  window.__cap = {};
  const hit = (u) => /aweme\/detail|subtitle/i.test(u || "");
  const orig = window.fetch;
  window.fetch = async function (...args) {
    const res = await orig.apply(window, args);
    try {
      const u = typeof args[0] === "string" ? args[0] : (args[0] && args[0].url) || "";
      if (hit(u)) window.__cap[u] = await res.clone().text();
    } catch (e) { /* interceptor must never break the page's own fetch */ }
    return res;
  };
  const oo = XMLHttpRequest.prototype.open, os = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function (m, u, ...r) { this.__u = u; return oo.call(this, m, u, ...r); };
  XMLHttpRequest.prototype.send = function (...a) {
    try { if (hit(this.__u)) this.addEventListener("load", () => { window.__cap[this.__u] = this.responseText; }); } catch (e) { /* same */ }
    return os.apply(this, a);
  };
});

// wait for the profile page to hydrate (video-card anchors present) BEFORE
// pushState — on a cold load the SPA router is not listening for popstate yet
await page.waitForFunction(
  () => document.querySelectorAll('a[href*="/video/"]').length > 2,
  undefined, { timeout: 20000 });

const waitCap = (ms) =>
  page.waitForFunction(
    () => Object.keys(window.__cap || {}).some((u) => /aweme\/v1\/web\/aweme\/detail/.test(u)),
    undefined, { timeout: ms });

const nav = (path) => page.evaluate((p) => {
  history.pushState({}, "", p);
  dispatchEvent(new PopStateEvent("popstate", { state: {} }));
}, path);

await nav("/video/" + ID);
try {
  await waitCap(15000);
} catch (e) {
  // second chance: navigate back to base first — pushState to the SAME url is
  // a no-op for the router, so it would never re-fetch the detail
  await nav("/user/self?showTab=record");
  await nav("/video/" + ID);
  await waitCap(15000);
}

const capText = await page.evaluate(() => {
  const u = Object.keys(window.__cap).find((u) => /aweme\/v1\/web\/aweme\/detail/.test(u));
  return u ? window.__cap[u] : "";
});
if (!capText) {
  const keys = await page.evaluate(() => Object.keys(window.__cap || {}));
  throw new Error("no aweme detail response captured for " + ID +
    "; __cap keys: " + ((keys.join(" | ")) || "(none)").slice(0, 300));
}

const j = JSON.parse(capText);
const d = j.aweme_detail;
if (!d) throw new Error("detail JSON has no aweme_detail (keys: " + Object.keys(j).join(",") + ")");
const v = d.video || {};
const first = (o) => (o && o.url_list && o.url_list[0]) || null;

// some videos carry captions; short videos essentially never do (see SKILL.md)
const subs = [];
const walk = (o, path) => {
  if (!o || typeof o !== "object") return;
  for (const k of Object.keys(o)) {
    const val = o[k], p = path + "." + k;
    if (/subtitle/i.test(k)) {
      if (typeof val === "string" && /^https?:/.test(val)) subs.push({ path: p, url: val });
      else if (Array.isArray(val)) val.forEach((s, i) => {
        if (s && s.url_list && s.url_list[0]) subs.push({ path: p + "[" + i + "]", url: s.url_list[0] });
        else if (typeof s === "string" && /^https?:/.test(s)) subs.push({ path: p + "[" + i + "]", url: s });
      });
    } else if (val && typeof val === "object") walk(val, p);
  }
};
walk(d, "");

const st = d.statistics || {};
const result = {
  id: d.aweme_id || ID,
  desc: d.desc || "",
  author: (d.author || {}).nickname || "",
  duration_ms: v.duration || null,
  stats: { digg: st.digg_count, comment: st.comment_count, share: st.share_count, collect: st.collection_count },
  play_url: first(v.play_addr) || first(v.download_addr),
  download_url: first(v.download_addr),
  subtitle_urls: subs,
};
if (!result.play_url) throw new Error("no play_url in detail for " + ID + " (image-text post?)");

// dynamic import: require() + top-level await in the same script = module-format error
const { writeFileSync } = await import("node:fs");
writeFileSync(OUT + "/detail.json", JSON.stringify(result, null, 2));
console.log("CAPTURED id=" + result.id + " author=" + result.author +
  " dur_ms=" + result.duration_ms + " digg=" + result.stats.digg +
  " subs=" + result.subtitle_urls.length);
console.log("DESC " + result.desc.slice(0, 150).replace(/\n/g, " "));
console.log("WROTE " + OUT + "/detail.json");
EOF

[ -f "$OUT/detail.json" ] || { echo "capture.sh: detail.json missing after ego round" >&2; exit 1; }