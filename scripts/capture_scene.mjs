#!/usr/bin/env node
/**
 * Deterministic 1.0x WebGL frame capturer for Wallpaper Engine `scene.pkg` wallpapers.
 * Uses `webwallgl` inside headless Chromium with a post-latch virtual clock so animation
 * playback speed is always exact 1.0x regardless of CPU/software rendering time.
 */
import http from "node:http";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { spawn, execFileSync } from "node:child_process";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..");

function parseArgs(argv) {
  const opts = {
    wpDir: "",
    outDir: "",
    frames: 96,
    fps: 15,
    width: 1280,
    height: 720,
    warmup: 2.0,
    props: "{}",
    chrome: process.env.CHROME_BIN || "",
    webwallgl: process.env.WEBWALLGL_JS || "",
    timeoutSec: 360,
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    const next = () => argv[++i];
    if (a === "--wp-dir") opts.wpDir = next();
    else if (a === "--out-dir") opts.outDir = next();
    else if (a === "--frames") opts.frames = Number(next());
    else if (a === "--fps") opts.fps = Number(next());
    else if (a === "--width") opts.width = Number(next());
    else if (a === "--height") opts.height = Number(next());
    else if (a === "--warmup") opts.warmup = Number(next());
    else if (a === "--props") opts.props = next();
    else if (a === "--chrome") opts.chrome = next();
    else if (a === "--webwallgl") opts.webwallgl = next();
    else if (a === "--timeout") opts.timeoutSec = Number(next());
  }
  return opts;
}

function findWebWallGL(explicitPath) {
  const candidates = [
    explicitPath,
    path.join(REPO_ROOT, "node_modules", "webwallgl", "webwallgl.global.min.js"),
    path.join(process.cwd(), "node_modules", "webwallgl", "webwallgl.global.min.js"),
  ].filter(Boolean);

  for (const p of candidates) {
    if (fs.existsSync(p)) return p;
  }
  throw new Error(
    "Could not locate webwallgl.global.min.js. Run `npm install` in the repo root or pass --webwallgl <path>."
  );
}

function whichSync(cmd) {
  try {
    const tool = process.platform === "win32" ? "where" : "which";
    const out = execFileSync(tool, [cmd], { stdio: ["ignore", "pipe", "ignore"] })
      .toString("utf8")
      .trim()
      .split(/\r?\n/)[0];
    return out && fs.existsSync(out) ? out : null;
  } catch {
    return null;
  }
}

function findChrome(explicitPath) {
  if (explicitPath && fs.existsSync(explicitPath)) return explicitPath;

  // 1. Playwright cache (prefer newest chromium revision)
  const pwRoot =
    process.platform === "darwin"
      ? path.join(os.homedir(), "Library", "Caches", "ms-playwright")
      : path.join(os.homedir(), ".cache", "ms-playwright");

  if (fs.existsSync(pwRoot)) {
    const dirs = fs
      .readdirSync(pwRoot)
      .filter((d) => /^chromium-\d+$/.test(d))
      .sort((a, b) => Number(b.split("-")[1]) - Number(a.split("-")[1]));
    for (const d of dirs) {
      const bins = [
        path.join(pwRoot, d, "chrome-linux64", "chrome"),
        path.join(pwRoot, d, "chrome-linux", "chrome"),
        path.join(pwRoot, d, "chrome-mac", "Chromium.app", "Contents", "MacOS", "Chromium"),
        path.join(pwRoot, d, "chrome-win", "chrome.exe"),
      ];
      for (const b of bins) {
        if (fs.existsSync(b)) return b;
      }
    }
  }

  // 2. System browsers
  const sysNames = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"];
  for (const name of sysNames) {
    const found = whichSync(name);
    if (found) return found;
  }

  const fixedPaths = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
  ];
  for (const p of fixedPaths) {
    if (fs.existsSync(p)) return p;
  }

  throw new Error(
    "Could not find Chrome/Chromium. Install Chromium or Playwright Chromium, or pass --chrome <path>."
  );
}

const opts = parseArgs(process.argv.slice(2));
if (!opts.wpDir || !opts.outDir) {
  console.error(
    "Usage: node capture_scene.mjs --wp-dir <dir> --out-dir <dir> [--frames 96] [--fps 15] [--width 1280] [--height 720] [--warmup 2.0] [--props '{}']"
  );
  process.exit(1);
}

const WP_DIR = path.resolve(opts.wpDir);
const OUT_DIR = path.resolve(opts.outDir);
const NUM_FRAMES = opts.frames;
const FPS = opts.fps;
const WIDTH = opts.width;
const HEIGHT = opts.height;
const WARMUP_MS = Math.max(0, Math.round(opts.warmup * 1000));
const USER_PROPS = JSON.parse(opts.props || "{}");
const WEBWALLGL_JS = findWebWallGL(opts.webwallgl);
const CHROME_BIN = findChrome(opts.chrome);

fs.mkdirSync(OUT_DIR, { recursive: true });

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".pkg": "application/octet-stream",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".gif": "image/gif",
  ".webp": "image/webp",
  ".mp3": "audio/mpeg",
  ".ogg": "audio/ogg",
  ".wav": "audio/wav",
  ".frag": "text/plain",
  ".vert": "text/plain",
};

const CAPTURE_HTML = `<!doctype html>
<html>
<head>
<meta charset="utf-8" />
<style>
  html, body { margin: 0; padding: 0; width: ${WIDTH}px; height: ${HEIGHT}px; overflow: hidden; background: #000; }
  #wp { position: fixed; inset: 0; width: ${WIDTH}px; height: ${HEIGHT}px; overflow: hidden; }
</style>
<script>
  const realPerfNow = performance.now.bind(performance);
  const realDateNow = Date.now.bind(Date);
  const realRAF = window.requestAnimationFrame.bind(window);
  const realCAF = window.cancelAnimationFrame.bind(window);

  let virtualMode = false;
  let virtualPerf = 0;
  let virtualDate = 0;
  let pendingRafs = new Map();
  let rafSeq = 1;

  performance.now = function() {
    return virtualMode ? virtualPerf : realPerfNow();
  };
  Date.now = function() {
    return virtualMode ? Math.floor(virtualDate) : realDateNow();
  };
  window.requestAnimationFrame = function(cb) {
    if (!virtualMode) return realRAF(cb);
    const id = ++rafSeq;
    pendingRafs.set(id, cb);
    return id;
  };
  window.cancelAnimationFrame = function(id) {
    if (!virtualMode) return realCAF(id);
    pendingRafs.delete(id);
  };

  function sendLog(msg) {
    fetch("/log", { method: "POST", body: String(msg) }).catch(() => {});
  }
  window.addEventListener("error", (e) => sendLog("ERR: " + e.message));
  window.addEventListener("unhandledrejection", (e) => sendLog("REJ: " + e.reason));
</script>
<script src="/webwallgl.global.min.js"></script>
</head>
<body>
<div id="wp"></div>
<script>
(async () => {
  const host = document.getElementById("wp");
  const { createScene, httpSource } = window.WebWallGL;
  let bakeDone = false;
  let needBake = false;

  const inst = createScene(host, {
    fit: "cover",
    fps: 60,
    volume: 0,
    renderDpr: 1,
    autoQuality: false,
    onDiagnostic: (msg, lvl) => {
      const s = String(msg ?? "");
      if (s.includes("待后台补烘 0")) bakeDone = true;
      else if (s.includes("待后台补烘")) needBake = true;
      if (s.includes("后台补烘完成")) bakeDone = true;
      if (lvl === "error" || s.includes("bake:") || s.includes("quality:") || s.includes("props hot")) {
        sendLog("[diag:" + lvl + "] " + s);
      }
    },
  });
  inst.on("error", (err) => {
    sendLog("SCENE_ERROR: " + (err && err.message ? err.message : err));
    fetch("/done?err=1", { method: "POST" });
  });

  sendLog("Loading scene...");
  await inst.load(httpSource("/wp"));
  if (typeof inst.setQuality === "function") {
    inst.setQuality({ postProcessing: "high" });
    sendLog("Forced postProcessing=high");
  }
  const userProps = ${JSON.stringify(USER_PROPS)};
  if (Object.keys(userProps).length > 0 && typeof inst.setProperties === "function") {
    inst.setProperties(userProps);
    sendLog("Applied userProps: " + JSON.stringify(userProps));
  }

  let canvas = null;
  for (let i = 0; i < 150; i++) {
    canvas = host.querySelector("canvas");
    if (canvas && canvas.width > 0 && canvas.height > 0) break;
    await new Promise(r => setTimeout(r, 100));
  }
  if (!canvas) {
    sendLog("No canvas found!");
    await fetch("/done?err=1", { method: "POST" });
    return;
  }

  // Wait for background bake (up to 30s)
  const tWait = realPerfNow();
  while (needBake && !bakeDone && realPerfNow() - tWait < 30000) {
    await new Promise(r => setTimeout(r, 200));
  }
  if (${WARMUP_MS} > 0) {
    await new Promise(r => setTimeout(r, ${WARMUP_MS}));
  }

  // Engage deterministic virtual clock and latch the render loop
  virtualPerf = realPerfNow();
  virtualDate = realDateNow();
  virtualMode = true;
  const tLatch = realPerfNow();
  while (pendingRafs.size < 1 && realPerfNow() - tLatch < 15000) {
    await new Promise(r => setTimeout(r, 50));
  }
  await new Promise(r => setTimeout(r, 200));
  // Sync virtualPerf AFTER the in-flight frame finished so virtualPerf >= lastFrameNow
  virtualPerf = realPerfNow() + 100;
  virtualDate = realDateNow() + 100;
  sendLog("Latched! pendingRafs=" + pendingRafs.size);

  const dtMs = 1000 / ${FPS};
  async function stepOneFrame() {
    virtualPerf += dtMs;
    virtualDate += dtMs;
    const batch = Array.from(pendingRafs.entries());
    pendingRafs.clear();
    await new Promise((resolve) => {
      realRAF(() => {
        for (const [, cb] of batch) {
          try { cb(virtualPerf); } catch (e) { sendLog("RAF ERR: " + e.message); }
        }
        resolve();
      });
    });
    const t0 = realPerfNow();
    while (pendingRafs.size < batch.length && realPerfNow() - t0 < 8000) {
      await new Promise(r => setTimeout(r, 10));
    }
    await new Promise(r => setTimeout(r, 5));
  }

  // Warm up 5 virtual frames so shaders/particles settle at exact dt
  for (let w = 0; w < 5; w++) await stepOneFrame();
  sendLog("Capturing ${NUM_FRAMES} frames at exact ${FPS}fps (dt=" + dtMs.toFixed(2) + "ms)...");

  for (let i = 0; i < ${NUM_FRAMES}; i++) {
    await stepOneFrame();
    const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/jpeg", 0.94));
    await fetch("/frame/" + String(i).padStart(4, "0") + ".jpg", {
      method: "POST",
      body: blob,
    });
    if (i % 15 === 0 || i === ${NUM_FRAMES} - 1) {
      sendLog("Captured frame " + (i + 1) + "/" + ${NUM_FRAMES} + " (" + blob.size + " bytes)");
    }
  }
  sendLog("All frames captured!");
  await fetch("/done", { method: "POST" });
})();
</script>
</body>
</html>`;

let savedFrames = 0;
let chromeProc = null;

const server = http.createServer((req, res) => {
  const url = new URL(req.url, "http://127.0.0.1");
  if (url.pathname === "/capture.html") {
    res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
    res.end(CAPTURE_HTML);
    return;
  }
  if (url.pathname === "/webwallgl.global.min.js") {
    res.writeHead(200, { "Content-Type": "application/javascript; charset=utf-8" });
    fs.createReadStream(WEBWALLGL_JS).pipe(res);
    return;
  }
  if (url.pathname === "/log" && req.method === "POST") {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => {
      console.log("[scene]", Buffer.concat(chunks).toString("utf8"));
      res.writeHead(204);
      res.end();
    });
    return;
  }
  if (url.pathname.startsWith("/frame/") && req.method === "POST") {
    const fname = path.basename(url.pathname);
    const outPath = path.join(OUT_DIR, fname);
    const ws = fs.createWriteStream(outPath);
    req.pipe(ws);
    ws.on("finish", () => {
      savedFrames++;
      res.writeHead(204);
      res.end();
    });
    return;
  }
  if (url.pathname === "/done") {
    const isErr = url.searchParams.get("err") === "1";
    res.writeHead(204);
    res.end(() => {
      console.log(`Finished. Saved ${savedFrames} frames. err=${isErr}`);
      if (chromeProc) chromeProc.kill("SIGTERM");
      server.close(() => process.exit(isErr ? 1 : 0));
    });
    return;
  }
  if (url.pathname.startsWith("/wp/")) {
    const rel = decodeURIComponent(url.pathname.slice(4));
    const filePath = path.resolve(WP_DIR, rel);
    const relFromWp = path.relative(WP_DIR, filePath);
    if (
      relFromWp.startsWith("..") ||
      path.isAbsolute(relFromWp) ||
      !fs.existsSync(filePath) ||
      fs.statSync(filePath).isDirectory()
    ) {
      res.writeHead(404);
      res.end("Not found");
      return;
    }
    const ext = path.extname(filePath).toLowerCase();
    res.writeHead(200, {
      "Content-Type": MIME[ext] || "application/octet-stream",
      "Content-Length": fs.statSync(filePath).size,
    });
    fs.createReadStream(filePath).pipe(res);
    return;
  }
  res.writeHead(404);
  res.end("Not found");
});

server.listen(0, "127.0.0.1", () => {
  const { port } = server.address();
  const targetUrl = `http://127.0.0.1:${port}/capture.html`;
  console.log(`Using Chrome: ${CHROME_BIN}`);
  console.log(`Using WebWallGL: ${WEBWALLGL_JS}`);
  chromeProc = spawn(
    CHROME_BIN,
    [
      "--headless=new",
      "--no-sandbox",
      "--disable-setuid-sandbox",
      "--disable-dev-shm-usage",
      "--enable-webgl",
      "--ignore-gpu-blocklist",
      "--use-gl=angle",
      "--use-angle=swiftshader",
      "--enable-unsafe-swiftshader",
      `--window-size=${WIDTH},${HEIGHT}`,
      "--autoplay-policy=no-user-gesture-required",
      targetUrl,
    ],
    { stdio: ["ignore", "pipe", "pipe"] }
  );

  chromeProc.on("exit", (code) => {
    if (savedFrames < NUM_FRAMES) {
      console.error("Chrome exited early with code", code);
      server.close(() => process.exit(1));
    }
  });
});

setTimeout(() => {
  console.error(`Timeout reached (${opts.timeoutSec}s)!`);
  if (chromeProc) chromeProc.kill("SIGKILL");
  server.close(() => process.exit(1));
}, opts.timeoutSec * 1000);
