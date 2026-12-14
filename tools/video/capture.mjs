#!/usr/bin/env node
// Demo video capture: steps the viewer frame by frame in headless Chrome (software WebGL) and encodes an MP4.
//
//   node tools/video/capture.mjs --run b787_final --out L:/Projects/gm-video/hangarscan.mp4
//
// Flags
//   --run <name>        headline run (featured name), used by segments with "run": "main"
//   --small <name>      small-object run for "run": "small" (default rat_v1_vehicle)
//   --out <mp4>         output video (default L:/Projects/gm-video/hangarscan_<run>.mp4)
//   --frames <dir>      PNG frame directory (default L:/Projects/gm-video/frames); old NNNNNN.png files are removed
//   --fps <n>           frames per second (default: storyboard, 30)
//   --scale <f>         render at f x 1920x1080 with the same page layout (0.5 for quick tests)
//   --only <ids>        comma-separated segment ids to render (the video then holds just those)
//   --slice <s>         render each segment in s seconds while still covering its whole timeline (quick tests)
//   --site <dir>        built site to serve (default out/site_ui, else web/dist)
//   --runs-dir <dir>    serve runs missing from the site's featured/ folder from here (read-only, run files only)
//   --storyboard <json> default tools/video/storyboard.json
//   --chrome <exe>, --ffmpeg <exe>, --no-video (frames only)
//
// Every number on screen comes from the run's own files (report.json, eval/metrics.json, audit/audit.json),
// rationale.json, or what the viewer parsed from replay.json, read at capture time through the same local
// server the page uses. The storyboard only holds template keys.
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "..", "..");
const require = createRequire(path.join(REPO, "web", "package.json"));
const { chromium } = require("playwright-core");

// ---------------------------------------------------------------- args
function parseArgs(argv) {
  const a = { small: "rat_v1_vehicle", scale: 1, slice: 0, video: true };
  for (let i = 0; i < argv.length; i++) {
    const k = argv[i];
    const v = () => {
      if (i + 1 >= argv.length) throw new Error(`${k} needs a value`);
      return argv[++i];
    };
    if (k === "--run") a.run = v();
    else if (k === "--small") a.small = v();
    else if (k === "--out") a.out = v();
    else if (k === "--frames") a.frames = v();
    else if (k === "--fps") a.fps = Number(v());
    else if (k === "--scale") a.scale = Number(v());
    else if (k === "--only") a.only = v().split(",").map((s) => s.trim()).filter(Boolean);
    else if (k === "--slice") a.slice = Number(v());
    else if (k === "--site") a.site = v();
    else if (k === "--runs-dir") a.runsDir = v();
    else if (k === "--storyboard") a.storyboard = v();
    else if (k === "--chrome") a.chrome = v();
    else if (k === "--ffmpeg") a.ffmpeg = v();
    else if (k === "--no-video") a.video = false;
    else if (k === "-h" || k === "--help") {
      console.log(fs.readFileSync(fileURLToPath(import.meta.url), "utf8").split("\n").slice(1, 20).join("\n"));
      process.exit(0);
    } else throw new Error(`unknown flag ${k}`);
  }
  if (!a.run) throw new Error("--run <featured run name> is required");
  if (!(a.scale > 0 && a.scale <= 2)) throw new Error("--scale must be in (0, 2]");
  return a;
}

const args = parseArgs(process.argv.slice(2));
const CHROME = args.chrome ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";
const FFMPEG = args.ffmpeg ?? "C:/tools/ffmpeg/ffmpeg-8.0.1-essentials_build/bin/ffmpeg.exe";
const SITE = path.resolve(args.site ?? (fs.existsSync(path.join(REPO, "out", "site_ui", "index.html")) ? path.join(REPO, "out", "site_ui") : path.join(REPO, "web", "dist")));
const FRAMES = path.resolve(args.frames ?? "L:/Projects/gm-video/frames");
const OUT = path.resolve(args.out ?? `L:/Projects/gm-video/hangarscan_${args.run}.mp4`);
const board = JSON.parse(fs.readFileSync(args.storyboard ?? path.join(HERE, "storyboard.json"), "utf8"));
const FPS = args.fps ?? board.fps ?? 30;
const W = board.width ?? 1920, H = board.height ?? 1080;
const RUNS = { main: args.run, small: args.small };

// ---------------------------------------------------------------- static server
// Same run files the hosting build copies (tools/hosting/build_site.py RUN_FILES): nothing else of a run is served.
const RUN_FILES = new Set(["replay.json", "report.json", "controller/object_preview.ply", "eval/metrics.json", "eval/coverage_curve.json", "eval/regions.csv", "audit/audit.json", "controller/export_stats.json"]);
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".glb": "model/gltf-binary", ".ply": "application/octet-stream", ".csv": "text/csv", ".pdf": "application/pdf", ".woff2": "font/woff2", ".wasm": "application/wasm" };

function resolveFile(urlPath) {
  const rel = decodeURIComponent(urlPath.split("?")[0]).replace(/^\/+/, "") || "index.html";
  if (rel.split("/").includes("..")) return null;
  const inSite = path.join(SITE, rel);
  if (fs.existsSync(inSite) && fs.statSync(inSite).isFile()) return inSite;
  const m = /^featured\/([A-Za-z0-9_.-]+)\/(.+)$/.exec(rel);
  if (m && args.runsDir && RUN_FILES.has(m[2])) {
    const f = path.join(args.runsDir, m[1], m[2]);
    if (fs.existsSync(f)) return f;
  }
  return null;
}

function startServer() {
  const srv = http.createServer((req, res) => {
    const f = resolveFile(req.url ?? "/");
    if (!f) {
      res.writeHead(404, { "content-type": "text/plain" });
      res.end("not found");
      return;
    }
    res.writeHead(200, { "content-type": TYPES[path.extname(f).toLowerCase()] ?? "application/octet-stream", "cache-control": "no-store" });
    fs.createReadStream(f).pipe(res);
  });
  return new Promise((ok) => srv.listen(0, "127.0.0.1", () => ok(srv)));
}

// ---------------------------------------------------------------- facts from files
const WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty"];
const word = (n) => (Number.isInteger(n) && n >= 0 && n < WORDS.length ? WORDS[n] : String(n));
const isNum = (v) => typeof v === "number" && Number.isFinite(v);
const int = (n) => (isNum(n) ? Math.round(n).toLocaleString("en-US") : null);
const pct = (v, d = 2) => (isNum(v) ? `${(v * 100).toFixed(d)}%` : null);
function dur(sec) {
  if (!isNum(sec)) return null;
  const s = Math.round(sec), h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
  return h ? `${h} h ${String(m).padStart(2, "0")} min` : m ? `${m} min ${String(r).padStart(2, "0")} s` : `${r} s`;
}

async function getJson(base, rel) {
  const r = await fetch(base + rel);
  if (!r.ok) return null;
  const t = await r.text();
  try {
    return JSON.parse(t);
  } catch {
    return null;
  }
}

/** Facts for one run, from its stored files plus the viewer's own parse of replay.json (`info`). */
async function runFacts(origin, name, info) {
  const base = `${origin}/featured/${name}/`;
  const [report, metrics, audit, stats] = await Promise.all(["report.json", "eval/metrics.json", "audit/audit.json", "controller/export_stats.json"].map((f) => getJson(base, f)));
  if (!report) throw new Error(`${name}: report.json not served`);
  const units = info.units ?? [];
  const count = (pred) => units.filter(pred).length;
  const coll = report.collisions?.count ?? (Array.isArray(report.collisions) ? report.collisions.length : null);
  const points = metrics?.accuracy?.points_total ?? stats?.output ?? null;
  const auditPass = audit ? audit.passed === true && (audit.failures ?? []).length === 0 : report.audit_pass;
  const f = {
    run: name,
    object: info.object,
    coverage_3mm: pct(metrics?.coverage_3mm ?? metrics?.coverage?.["3mm"]),
    rms_mm: isNum(metrics?.accuracy?.rms_0_100mm_mm) ? `${metrics.accuracy.rms_0_100mm_mm.toFixed(2)} mm` : null,
    mission_time: dur(report.mission_time_s),
    sensors: Array.isArray(report.sensors_used) ? String(report.sensors_used.length) : null,
    sensors_of: Array.isArray(report.sensors_used) ? `${report.sensors_used.length} of 20` : null,
    collisions_n: isNum(coll) ? String(coll) : null,
    collisions_sentence: !isNum(coll) ? null : coll === 0 ? "No collisions: every unit kept clear of the aircraft, the hangar and the other units" : `${coll} ${coll === 1 ? "collision" : "collisions"}, each detected and logged with time and parts`,
    audit: auditPass === true ? "Passed" : auditPass === false ? "Failed" : null,
    audit_rows: int(audit?.checks?.rows?.rows_checked ?? audit?.n_ply_rows),
    points: int(points),
    rovers: word(count((u) => u.kind === "rover")),
    high: word(count((u) => u.type === "high")),
    low: word(count((u) => u.type === "low")),
    cranes: word(count((u) => u.kind === "crane")),
    crane_heads: word(units.filter((u) => u.kind === "crane").reduce((s, u) => s + u.sensors, 0)),
    fixed: word(count((u) => u.kind === "fixed")),
  };
  return f;
}

async function designFacts(origin) {
  const r = await getJson(`${origin}/`, "rationale/rationale.json");
  if (!r || !Array.isArray(r.options)) return {};
  const st = (o) => String(o.status ?? "");
  return {
    options: word(r.options.length),
    measured: word(r.options.filter((o) => st(o) === "measured" || st(o) === "final").length),
    chosen: word(r.options.filter((o) => st(o) === "final").length),
  };
}

/** Fill {ns.key} from facts; {ns.Key} capitalises. A missing value stops the capture instead of showing a guess. */
function fill(text, facts) {
  return String(text).replace(/\{(\w+)\.(\w+)\}/g, (_, ns, key) => {
    const table = facts[ns] ?? {};
    let v = table[key];
    if (v == null && /^[A-Z]/.test(key)) {
      const low = table[key[0].toLowerCase() + key.slice(1)];
      if (low != null) v = low[0].toUpperCase() + low.slice(1);
    }
    if (v == null) throw new Error(`storyboard: no value for {${ns}.${key}} (missing in the run files?)`);
    return v;
  });
}
const fillCard = (c, facts) => c && JSON.parse(JSON.stringify(c), (k, v) => (typeof v === "string" ? fill(v, facts) : v));

// ---------------------------------------------------------------- tracks
const smooth = (x) => x * x * (3 - 2 * x);
/** Value of keyframed numeric fields at u in [0,1], eased between keys. */
function track(keys, u, fields, resolve = (v) => v) {
  if (!keys?.length) return null;
  if (u <= keys[0].at) return Object.fromEntries(fields.map((f) => [f, resolve(keys[0][f])]));
  for (let i = 0; i < keys.length - 1; i++) {
    const a = keys[i], b = keys[i + 1];
    if (u <= b.at) {
      const x = b.at > a.at ? smooth((u - a.at) / (b.at - a.at)) : 1;
      return Object.fromEntries(fields.map((f) => [f, resolve(a[f]) + (resolve(b[f]) - resolve(a[f])) * x]));
    }
  }
  const z = keys[keys.length - 1];
  return Object.fromEntries(fields.map((f) => [f, resolve(z[f])]));
}
/** Mission time keys ease only at the ends; the inner keys keep a steady clock between them. */
function timeAt(keys, u, end) {
  const T = (v) => (v === "end" ? end : Number(v));
  if (!keys?.length) return null;
  const v = Math.min(Math.max(u, 0), 1);
  for (let i = 0; i < keys.length - 1; i++) {
    const a = keys[i], b = keys[i + 1];
    if (v <= b.at) return T(a.t) + (T(b.t) - T(a.t)) * ((v - a.at) / Math.max(b.at - a.at, 1e-9));
  }
  return T(keys[keys.length - 1].t);
}
const lastAt = (items, u) => (items ?? []).filter((c) => c.at <= u + 1e-9).pop() ?? null;

// ---------------------------------------------------------------- page
async function openRun(page, origin, name, route) {
  const url = `${origin}/?capture=1&run=./featured/${name}/${route ?? "#/mission"}`;
  await page.goto(url, { waitUntil: "load" });
  await page.waitForFunction(() => !!window.__hs, null, { timeout: 120_000 });
  await page.evaluate(() => window.__hs.ready());
}

function clearFrames(dir) {
  fs.mkdirSync(dir, { recursive: true });
  for (const f of fs.readdirSync(dir)) if (/^\d{6}\.png$/.test(f)) fs.unlinkSync(path.join(dir, f));
}

async function main() {
  const segs = board.segments.filter((s) => !args.only || args.only.includes(s.id));
  if (!segs.length) throw new Error(`no segment matches --only ${args.only}`);
  for (const s of segs) {
    const name = RUNS[s.run ?? "main"];
    if (!resolveFile(`/featured/${name}/replay.json`)) throw new Error(`run ${name} is not in ${SITE}/featured/ (pass --runs-dir to serve it from the runs folder)`);
  }
  clearFrames(FRAMES);
  const srv = await startServer();
  const origin = `http://127.0.0.1:${srv.address().port}`;
  const browser = await chromium.launch({
    executablePath: CHROME,
    headless: true,
    args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--hide-scrollbars", "--mute-audio", "--disable-background-timer-throttling", "--disable-renderer-backgrounding"],
  });
  const timing = [];
  let frameNo = 0;
  try {
    const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: args.scale });
    const page = await ctx.newPage();
    // raw CDP capture: one compositor frame and a fast PNG encoder, no extra page work per frame
    const cdp = await ctx.newCDPSession(page);
    page.on("pageerror", (e) => console.error(`page error: ${e.message}`));
    const facts = { design: await designFacts(origin) };
    let loaded = null;
    for (const seg of segs) {
      const name = RUNS[seg.run ?? "main"];
      const route = seg.route ?? null;
      const t0 = Date.now();
      if (loaded !== name) {
        await openRun(page, origin, name, route);
        loaded = name;
      } else if (route) {
        await page.evaluate((h) => window.__hs.setRoute(h), route);
      }
      const ns = seg.run ?? "main";
      if (!facts[ns]) facts[ns] = await runFacts(origin, name, await page.evaluate(() => window.__hs.info()));
      const info = await page.evaluate(() => window.__hs.info());
      // reset per-segment state
      await page.evaluate(async ({ card, cam }) => {
        const h = window.__hs;
        h.setCard(card);
        h.setCaption("");
        h.setOrbit(null);
        if (cam) window.__viewer.setCam(cam);
        await h.settle(2);
      }, { card: fillCard(seg.card, facts) ?? null, cam: seg.camera ?? null });
      // scroll targets resolve against the page as laid out now
      let scrollKeys = null;
      if (seg.scroll) {
        scrollKeys = [];
        for (const k of seg.scroll) {
          // a key is an element (sel, dy) or a page offset (y: pixels or "max")
          const o = await page.evaluate((s) => window.__hs.offsetOf(s), k.sel ?? ".main > *");
          if (!o) throw new Error(`${seg.id}: nothing matches ${k.sel}`);
          const y = k.sel ? o.top + (k.dy ?? 0) : k.y === "max" ? o.max : Number(k.y ?? 0);
          scrollKeys.push({ at: k.at, y: Math.min(Math.max(y, 0), o.max) });
        }
      }
      const n = Math.max(1, Math.round((args.slice > 0 ? Math.min(args.slice, seg.dur) : seg.dur) * FPS));
      const segStart = Date.now();
      let clicked = 0, caption = null, last = null;
      const clicks = seg.clicks ?? [];
      const perFrame = [];
      let shotMs = 0;
      for (let i = 0; i < n; i++) {
        const u = n > 1 ? i / (n - 1) : 0;
        const file = path.join(FRAMES, `${String(frameNo).padStart(6, "0")}.png`);
        if (seg.static && last) {
          fs.copyFileSync(last, file);
          frameNo++;
          continue;
        }
        const fs0 = Date.now();
        const due = [];
        while (clicked < clicks.length && clicks[clicked].at <= u + 1e-9) due.push(clicks[clicked++]);
        const cap = lastAt(seg.captions, u);
        const text = cap ? fill(cap.text, facts) : "";
        const o = track(seg.orbit, u, ["az", "el", "ds"]);
        const rel = seg.orbit ? !!(lastAt(seg.orbit, u) ?? seg.orbit[0]).rel : false;
        const state = {
          t: seg.time ? timeAt(seg.time, u, info.duration) : null,
          orbit: o ? [o.az, o.el, o.ds, rel] : null,
          caption: text !== caption ? text : null,
          clicks: due.map((c) => [c.sel, c.text ?? null]),
          scroll: scrollKeys ? track(scrollKeys, u, ["y"]).y : null,
          wall: frameNo / FPS,
          // after a click the view may reload (Studio remounts per tab): wait two frames
          frames: due.length ? 2 : 1,
        };
        caption = text;
        await page.evaluate(async (s) => {
          const h = window.__hs;
          for (const [sel, txt] of s.clicks) h.click(sel, txt ?? undefined);
          if (s.t !== null) h.setTime(s.t);
          if (s.orbit) h.setOrbit(...s.orbit);
          if (s.caption !== null) h.setCaption(s.caption);
          if (s.scroll !== null) h.scrollMain(s.scroll);
          h.setWallTime(s.wall);
          await h.settle(s.frames);
        }, state);
        const fs1 = Date.now();
        const { data } = await cdp.send("Page.captureScreenshot", { format: "png", optimizeForSpeed: true, clip: { x: 0, y: 0, width: W, height: H, scale: args.scale } });
        fs.writeFileSync(file, Buffer.from(data, "base64"));
        last = file;
        frameNo++;
        perFrame.push(Date.now() - fs0);
        shotMs += Date.now() - fs1;
        if (i % 30 === 0 || i === n - 1) process.stdout.write(`\r${seg.id}: frame ${i + 1}/${n}, ${(perFrame[perFrame.length - 1] / 1000).toFixed(2)} s/frame   `);
      }
      const rendered = perFrame.length;
      const mean = rendered ? perFrame.reduce((a, b) => a + b, 0) / rendered / 1000 : 0;
      const shot = rendered ? shotMs / rendered / 1000 : 0;
      timing.push({ segment: seg.id, run: name, frames: n, rendered, setup_s: (segStart - t0) / 1000, seconds_per_frame: Number(mean.toFixed(3)), screenshot_s: Number(shot.toFixed(3)), wall_s: (Date.now() - t0) / 1000 });
      process.stdout.write(`\r${seg.id}: ${n} frames, ${rendered} rendered, ${mean.toFixed(2)} s per rendered frame (screenshot ${shot.toFixed(2)} s), setup ${((segStart - t0) / 1000).toFixed(1)} s\n`);
    }
  } finally {
    await browser.close();
    srv.close();
  }
  const summary = { run: args.run, small: args.small, fps: FPS, scale: args.scale, slice: args.slice || null, size: [Math.round(W * args.scale), Math.round(H * args.scale)], frames: frameNo, segments: timing };
  fs.writeFileSync(path.join(FRAMES, "timing.json"), JSON.stringify(summary, null, 2) + "\n");
  if (!args.video) return;
  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  const total = frameNo / FPS;
  const vf = ["scale=trunc(iw/2)*2:trunc(ih/2)*2", "fade=t=in:st=0:d=0.5", `fade=t=out:st=${Math.max(total - 0.6, 0).toFixed(3)}:d=0.6`].join(",");
  const ff = spawnSync(FFMPEG, ["-y", "-hide_banner", "-loglevel", "error", "-framerate", String(FPS), "-i", path.join(FRAMES, "%06d.png"), "-vf", vf, "-c:v", "libx264", "-preset", "slow", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", OUT], { stdio: "inherit" });
  if (ff.status !== 0) throw new Error(`ffmpeg failed (${ff.status})`);
  console.log(`wrote ${OUT} (${frameNo} frames, ${total.toFixed(1)} s)`);
}

main().catch((e) => {
  console.error(e?.stack ?? e);
  process.exit(1);
});
