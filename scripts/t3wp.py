#!/usr/bin/env python3
"""
t3wp — Turn Wallpaper Engine scenes, videos, GIFs, or images into native animated WebP
environment themes for T3 Code with zero core code modifications.
"""
import argparse
import colorsys
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

SCRIPT_DIR = Path(__file__).resolve().parent
CAPTURE_SCENE_JS = SCRIPT_DIR / "capture_scene.mjs"
RESERVED_IDS = {"system", "light", "dark", "t3-chat", "default", "custom"}
VIDEO_EXTS = {".mp4", ".webm", ".mov", ".mkv", ".avi", ".m4v"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}

WIDGET_KEY_PATTERNS = (
    "datetime",
    "date_time",
    "clock",
    "calendar",
    "mediaintegration",
    "media_integration",
    "nowplaying",
    "now_playing",
    "spotify",
    "audiobar",
    "audio_bar",
    "visualizer",
    "oscilloscope",
)
HIDE_LABEL_WORDS = ("hide", "hidden", "off", "none", "disable", "disabled")


def slugify(text: str) -> str:
    s = re.sub(r"\[.*?\]|\(.*?\)", "", text)
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return s or "custom-wallpaper"


def rgb_to_hex(rgb) -> str:
    return "#{:02x}{:02x}{:02x}".format(
        max(0, min(255, int(round(rgb[0])))),
        max(0, min(255, int(round(rgb[1])))),
        max(0, min(255, int(round(rgb[2])))),
    )


def rel_luminance(rgb) -> float:
    def ch(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * ch(rgb[0]) + 0.7152 * ch(rgb[1]) + 0.0722 * ch(rgb[2])


def contrast_ratio(rgb1, rgb2) -> float:
    l1, l2 = rel_luminance(rgb1), rel_luminance(rgb2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def extract_palette(frame_paths: list[str]) -> dict:
    """Sample up to 5 frames and extract a WCAG-friendly dark palette."""
    step = max(1, len(frame_paths) // 5)
    samples = frame_paths[::step][:5]

    thumbs = [
        Image.open(p).convert("RGB").resize((160, 90), Image.Resampling.LANCZOS)
        for p in samples
    ]
    strip = Image.new("RGB", (160 * len(thumbs), 90))
    for idx, im in enumerate(thumbs):
        strip.paste(im, (idx * 160, 0))

    quant = strip.quantize(colors=16, method=Image.Quantize.MEDIANCUT)
    palette_raw = quant.getpalette()
    counts = quant.getcolors(maxcolors=32) or []
    total_px = sum(c for c, _ in counts) or 1

    clusters = []
    for count, idx in sorted(counts, reverse=True):
        r, g, b = palette_raw[idx * 3 : idx * 3 + 3]
        h, l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
        clusters.append(
            {
                "rgb": (r, g, b),
                "hex": rgb_to_hex((r, g, b)),
                "hls": (h, l, s),
                "weight": count / total_px,
            }
        )

    # 1. Dominant hue for dark canvas
    bg_candidate = max(
        clusters,
        key=lambda c: c["weight"] * (0.25 + c["hls"][2]) * (1.1 - abs(c["hls"][1] - 0.35)),
    )
    bg_h, _, bg_s = bg_candidate["hls"]
    canvas_s = min(0.38, max(0.14, bg_s * 0.45)) if bg_s > 0.08 else 0.08
    canvas_l = 0.085
    canvas_rgb = tuple(int(round(x * 255)) for x in colorsys.hls_to_rgb(bg_h, canvas_l, canvas_s))

    # 2. Accent color with monochrome fallback
    def accent_score(c):
        _, l, s = c["hls"]
        if s < 0.22 or l < 0.18 or l > 0.90:
            return 0.0
        return (s**1.4) * (c["weight"] ** 0.45) * (1.0 - abs(l - 0.58))

    accent_cand = max(clusters, key=accent_score)
    if accent_score(accent_cand) == 0.0:
        # Monochrome / desaturated fallback: pick most saturated cluster or clean blue-gray
        sat_cand = max(clusters, key=lambda c: c["hls"][2])
        if sat_cand["hls"][2] >= 0.08:
            acc_h, acc_l, acc_s = sat_cand["hls"]
            acc_s = max(0.35, min(0.65, acc_s * 2.0))
            acc_l = 0.65
        else:
            acc_h, acc_l, acc_s = 0.60, 0.72, 0.55  # clean neutral accent fallback
    else:
        acc_h, acc_l, acc_s = accent_cand["hls"]
        acc_s = min(0.92, max(0.55, acc_s))
        acc_l = min(0.74, max(0.56, acc_l))

    accent_rgb = tuple(int(round(x * 255)) for x in colorsys.hls_to_rgb(acc_h, acc_l, acc_s))
    while contrast_ratio(accent_rgb, canvas_rgb) < 5.5 and acc_l < 0.85:
        acc_l += 0.03
        accent_rgb = tuple(int(round(x * 255)) for x in colorsys.hls_to_rgb(acc_h, acc_l, acc_s))

    sel_rgb = tuple(
        int(round(x * 255)) for x in colorsys.hls_to_rgb(acc_h, 0.24, min(0.55, acc_s * 0.65))
    )

    return {
        "canvas": rgb_to_hex(canvas_rgb),
        "accent": rgb_to_hex(accent_rgb),
        "terminalSelection": rgb_to_hex(sel_rgb),
        "top_clusters": [c["hex"] for c in clusters[:6]],
    }


def detect_clean_widget_props(project_json_path: Path) -> dict:
    """Auto-detect clock/date/media widget properties in Wallpaper Engine project.json."""
    if not project_json_path.is_file():
        return {}
    data = json.loads(project_json_path.read_text(encoding="utf-8"))
    props = data.get("general", {}).get("properties", {})
    cleaned = {}
    for key, spec in props.items():
        if not isinstance(spec, dict):
            continue
        k_low = key.lower()
        text_low = str(spec.get("text", "")).lower()
        is_widget = any(pat in k_low or pat in text_low for pat in WIDGET_KEY_PATTERNS)
        if not is_widget:
            continue
        ptype = spec.get("type")
        if ptype == "bool":
            cleaned[key] = False
        elif ptype == "combo":
            for opt in spec.get("options", []):
                lbl = str(opt.get("label", "")).lower()
                if any(w in lbl for w in HIDE_LABEL_WORDS):
                    cleaned[key] = str(opt.get("value", "0"))
                    break
    return cleaned


def list_project_props(wp_dir: Path) -> None:
    pj = wp_dir / "project.json"
    if not pj.is_file():
        print(f"No project.json found in {wp_dir}", file=sys.stderr)
        sys.exit(1)
    data = json.loads(pj.read_text(encoding="utf-8"))
    print(f"Title: {data.get('title', wp_dir.name)}")
    print(f"Type:  {data.get('type', 'unknown')}  |  File: {data.get('file', '')}")
    auto_clean = detect_clean_widget_props(pj)
    props = data.get("general", {}).get("properties", {})
    print("\nConfigurable properties:")
    for key, spec in props.items():
        if not isinstance(spec, dict):
            continue
        ptype = spec.get("type")
        if ptype not in ("bool", "combo", "slider", "color"):
            continue
        val = spec.get("value")
        txt = spec.get("text", "")
        note = f"  [auto-cleaned -> {auto_clean[key]!r}]" if key in auto_clean else ""
        if ptype == "combo":
            opts = ", ".join(f"{o.get('value')}={o.get('label')}" for o in spec.get("options", []))
            print(f"  {key} (combo, default={val!r}) — {txt}{note}\n      options: {opts}")
        else:
            print(f"  {key} ({ptype}, default={val!r}) — {txt}{note}")


def list_frames(frames_dir: Path) -> list[str]:
    frames = sorted(glob.glob(str(frames_dir / "*.jpg")))
    if not frames:
        frames = sorted(glob.glob(str(frames_dir / "*.png")))
    return frames


def make_seamless_loop(frames: list[str], out_dir: Path, overlap: int) -> list[str]:
    """Crossfade tail `overlap` frames into head `overlap` frames using smoothstep."""
    out_dir.mkdir(parents=True, exist_ok=True)
    n = len(frames)
    if overlap <= 0 or n <= overlap * 2:
        return frames

    loop_len = n - overlap
    result = []
    for i in range(loop_len):
        if i < overlap:
            t = (i + 1) / (overlap + 1)
            alpha = t * t * (3.0 - 2.0 * t)
            im_tail = Image.open(frames[loop_len + i]).convert("RGB")
            im_head = Image.open(frames[i]).convert("RGB")
            out_path = str(out_dir / f"{i:04d}.png")
            Image.blend(im_tail, im_head, alpha).save(out_path, format="PNG", compress_level=1)
            result.append(out_path)
        else:
            result.append(frames[i])
    return result


def encode_animated_webp(
    frames: list[str],
    out_webp: Path,
    delay_ms: int,
    start_quality: int,
    max_bytes: int,
) -> tuple[int, int, int]:
    img2webp = shutil.which("img2webp")
    if img2webp:
        qualities = [q for q in (start_quality, 66, 56, 46, 36) if q <= start_quality]
        if start_quality not in qualities:
            qualities.insert(0, start_quality)

        for q in qualities:
            tmp_out = out_webp.with_suffix(".tmp.webp")
            cmd = [
                img2webp,
                "-loop", "0",
                "-lossy",
                "-d", str(delay_ms),
                "-q", str(q),
                "-m", "4",
                *frames,
                "-o", str(tmp_out),
            ]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            size = tmp_out.stat().st_size
            print(f"  img2webp q={q}: {size / (1024 * 1024):.2f} MB ({len(frames)} frames)")
            if size <= max_bytes:
                os.replace(tmp_out, out_webp)
                return size, q, len(frames)
            tmp_out.unlink(missing_ok=True)

        # Subsample every 2nd frame if still over budget
        sub_frames = frames[::2]
        tmp_out = out_webp.with_suffix(".tmp.webp")
        cmd = [
            img2webp,
            "-loop", "0",
            "-lossy",
            "-d", str(delay_ms * 2),
            "-q", "52",
            "-m", "4",
            *sub_frames,
            "-o", str(tmp_out),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        size = tmp_out.stat().st_size
        os.replace(tmp_out, out_webp)
        print(f"  img2webp subsampled q=52: {size / (1024 * 1024):.2f} MB ({len(sub_frames)} frames)")
        return size, 52, len(sub_frames)

    # Fallback: Pillow save_all WebP (if compiled with webp_anim)
    try:
        qualities = [q for q in (start_quality, 66, 56, 46, 36) if q <= start_quality]
        if start_quality not in qualities:
            qualities.insert(0, start_quality)

        imgs = [Image.open(f).convert("RGB") for f in frames]
        for q in qualities:
            tmp_out = out_webp.with_suffix(".tmp.webp")
            imgs[0].save(
                tmp_out,
                format="WEBP",
                save_all=True,
                append_images=imgs[1:],
                duration=delay_ms,
                loop=0,
                quality=q,
                method=4,
            )
            size = tmp_out.stat().st_size
            print(f"  Pillow WebP q={q}: {size / (1024 * 1024):.2f} MB ({len(frames)} frames)")
            if size <= max_bytes:
                os.replace(tmp_out, out_webp)
                return size, q, len(frames)
            tmp_out.unlink(missing_ok=True)

        # Subsample every 2nd frame if still over budget
        sub_imgs = imgs[::2]
        tmp_out = out_webp.with_suffix(".tmp.webp")
        sub_imgs[0].save(
            tmp_out,
            format="WEBP",
            save_all=True,
            append_images=sub_imgs[1:],
            duration=delay_ms * 2,
            loop=0,
            quality=52,
            method=4,
        )
        size = tmp_out.stat().st_size
        os.replace(tmp_out, out_webp)
        print(f"  Pillow WebP subsampled q=52: {size / (1024 * 1024):.2f} MB ({len(sub_imgs)} frames)")
        return size, 52, len(sub_imgs)
    except Exception as exc:
        raise RuntimeError(
            "img2webp not found and Pillow animated WebP fallback failed. "
            "Install libwebp (`brew install webp` or `sudo apt install webp`)."
        ) from exc


def extract_frames_from_media(
    media_path: Path,
    out_dir: Path,
    fps: int,
    total_frames: int,
    width: int,
    height: int,
    start_sec: float,
) -> list[str]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is required to extract frames from video/GIF files.")
    duration_sec = total_frames / float(fps)
    vf = (
        f"fps={fps},"
        f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={width}:{height}"
    )
    cmd = [
        ffmpeg,
        "-y",
        "-ss", str(start_sec),
        "-t", f"{duration_sec:.3f}",
        "-i", str(media_path),
        "-vf", vf,
        "-q:v", "2",
        str(out_dir / "%04d.jpg"),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return list_frames(out_dir)


def build_css(
    wp_opacity: float = 0.28,
    wp_blur: str = "1.5px",
    wp_brightness: float = 0.88,
    wp_saturate: float = 1.12,
    clean_context_strip: bool = True,
    header_style: str = "transparent",
) -> str:
    if header_style in ("glass", "transparent"):
        bg_selector = ':has(> [data-workspace-area="conversation"])'
        extra_conv_transparent = """
[data-workspace-area="conversation"] {
  background: transparent !important;
  background-color: transparent !important;
}
"""
    else:
        bg_selector = '[data-workspace-area="conversation"]'
        extra_conv_transparent = ""

    css = f"""/* === Wallpaper Controls (tune opacity / blur / brightness here) === */
:root {{
  --wp-opacity: {wp_opacity};
  --wp-blur: {wp_blur};
  --wp-brightness: {wp_brightness};
  --wp-saturate: {wp_saturate};
}}

/* Animated wallpaper behind the conversation area without affecting text clarity */
{bg_selector} {{
  position: relative;
  isolation: isolate;
}}

{bg_selector}::before {{
  content: "";
  position: absolute;
  inset: 0;
  z-index: -1;
  pointer-events: none;
  background: var(--theme-background-image) center / cover no-repeat;
  opacity: var(--wp-opacity, {wp_opacity});
  filter: blur(var(--wp-blur, {wp_blur})) brightness(var(--wp-brightness, {wp_brightness})) saturate(var(--wp-saturate, {wp_saturate}));
  will-change: opacity;
}}

/* Subtle edge vignette so center text stays crisp and easy to read */
{bg_selector}::after {{
  content: "";
  position: absolute;
  inset: 0;
  z-index: -1;
  pointer-events: none;
  background: radial-gradient(
    ellipse at center,
    transparent 35%,
    color-mix(in srgb, var(--background, #0b101a) 55%, transparent) 100%
  );
}}
{extra_conv_transparent}"""
    if header_style == "glass":
        css += """
/* Frosted glass header so the wallpaper extends seamlessly to the top edge */
[data-chat-header] {
  background: color-mix(in srgb, var(--background, #0b101a) 42%, transparent) !important;
  backdrop-filter: blur(12px) saturate(1.15) !important;
  -webkit-backdrop-filter: blur(12px) saturate(1.15) !important;
  border-bottom-color: color-mix(in srgb, var(--foreground, #ffffff) 8%, transparent) !important;
}
"""
    elif header_style == "transparent":
        css += """
/* Fully transparent header so the wallpaper extends seamlessly to the top edge */
[data-chat-header] {
  background: transparent !important;
  background-color: transparent !important;
  backdrop-filter: none !important;
  -webkit-backdrop-filter: none !important;
  border-bottom-color: transparent !important;
  box-shadow: none !important;
}
"""
    if clean_context_strip:
        css += """
/* Remove the opaque rectangular strip beneath the rounded composer (Full access / branch) */
[data-slot="composer-context-strip"],
[data-slot="composer-context-strip"]::before,
[data-slot="composer-context-strip"]::after {
  background: transparent !important;
  background-color: transparent !important;
  backdrop-filter: none !important;
  -webkit-backdrop-filter: none !important;
  box-shadow: none !important;
  border-color: transparent !important;
}
"""
    return css


def parse_existing_css_settings(css_text: str) -> dict:
    """Extract existing --wp-* CSS variables, header style, and context-strip setting from theme CSS."""
    settings = {
        "opacity": 0.28,
        "blur": "1.5px",
        "brightness": 0.88,
        "saturate": 1.12,
        "clean_context_strip": True,
        "header_style": "solid",
    }
    if not css_text:
        return settings
    m_op = re.search(r"--wp-opacity\s*:\s*([0-9.]+)\s*;", css_text)
    if m_op:
        settings["opacity"] = float(m_op.group(1))
    m_bl = re.search(r"--wp-blur\s*:\s*([^;]+)\s*;", css_text)
    if m_bl:
        settings["blur"] = m_bl.group(1).strip()
    m_br = re.search(r"--wp-brightness\s*:\s*([0-9.]+)\s*;", css_text)
    if m_br:
        settings["brightness"] = float(m_br.group(1))
    m_sa = re.search(r"--wp-saturate\s*:\s*([0-9.]+)\s*;", css_text)
    if m_sa:
        settings["saturate"] = float(m_sa.group(1))
    settings["clean_context_strip"] = 'composer-context-strip' in css_text
    if '[data-chat-header]' in css_text:
        settings["header_style"] = "glass" if "backdrop-filter: blur(" in css_text else "transparent"
    return settings


def write_theme_json_atomic(themes_dir: Path, theme_id: str, theme_obj: dict) -> Path:
    themes_dir.mkdir(parents=True, exist_ok=True)
    json_path = themes_dir / f"{theme_id}.json"
    tmp_path = themes_dir / f".{theme_id}.json.tmp"
    tmp_path.write_text(json.dumps(theme_obj, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, json_path)
    return json_path


def parse_args():
    p = argparse.ArgumentParser(
        prog="t3wp",
        description="Convert Wallpaper Engine scenes, videos, GIFs, or images into T3 Code animated WebP themes.",
    )
    p.add_argument("input", nargs="?", help="Path to Wallpaper Engine folder, video, GIF, or static image")
    p.add_argument("--list-props", action="store_true", help="List configurable Wallpaper Engine properties and exit")
    p.add_argument("--css-only", action="store_true", help="Update CSS/colors of an existing theme JSON without re-rendering WebP")
    p.add_argument("--id", dest="theme_id", help="Theme ID (filename without extension, e.g. persona3-reload)")
    p.add_argument("--name", dest="theme_name", help="Display name in T3 Code Appearance settings")
    p.add_argument("--themes-dir", default=str(Path.home() / ".t3" / "userdata" / "themes"), help="T3 Code themes directory")
    p.add_argument("--fps", type=int, default=15, help="Playback/capture FPS (default: 15)")
    p.add_argument("--duration", type=float, default=5.33, help="Loop duration in seconds (default: 5.33)")
    p.add_argument("--overlap", type=int, default=16, help="Seamless crossfade overlap frames, 0 to disable (default: 16)")
    p.add_argument("--width", type=int, default=1280, help="Output width in pixels (default: 1280)")
    p.add_argument("--height", type=int, default=720, help="Output height in pixels (default: 720)")
    p.add_argument("--start", type=float, default=0.0, help="Start offset in seconds for video inputs (default: 0.0)")
    p.add_argument("--warmup", type=float, default=2.0, help="Warmup seconds for scene.pkg WebGL capture (default: 2.0)")
    p.add_argument("--quality", type=int, default=76, help="Starting WebP lossy quality 1-100 (default: 76)")
    p.add_argument("--max-mb", type=float, default=15.2, help="Max WebP size in MB (T3 Code limit is 16 MB; default: 15.2)")
    p.add_argument("--opacity", type=float, default=None, help="Wallpaper opacity 0.0-1.0 (default: 0.28)")
    p.add_argument("--blur", default=None, help="CSS blur filter (default: 1.5px)")
    p.add_argument("--brightness", type=float, default=None, help="CSS brightness multiplier (default: 0.88)")
    p.add_argument("--saturate", type=float, default=None, help="CSS saturation multiplier (default: 1.12)")
    p.add_argument("--canvas", help="Override dark canvas hex color (e.g. #0d161e)")
    p.add_argument("--accent", help="Override accent hex color (e.g. #2895f6)")
    p.add_argument("--selection", help="Override terminalSelection hex color")
    p.add_argument("--props", default="{}", help="JSON dict of Wallpaper Engine user properties to apply")
    p.add_argument(
        "--clean-widgets",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Auto-hide clock/date/media widgets in Wallpaper Engine scenes (default: enabled)",
    )
    p.add_argument(
        "--header-style",
        choices=("solid", "glass", "transparent"),
        default=None,
        help="Top chat header style: transparent (default, wallpaper extends to top edge), glass (frosted over wallpaper), or solid",
    )
    p.add_argument(
        "--keep-context-strip",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Keep T3 Code's default opaque background on the composer context strip",
    )
    p.add_argument("--chrome", default="", help="Path to Chrome/Chromium binary (auto-detected if omitted)")
    p.add_argument("--webwallgl", default="", help="Path to webwallgl.global.min.js (auto-detected if omitted)")
    p.add_argument("--activate", action="store_true", help="Run `t3 theme set <id>` after publishing")
    return p.parse_args()


def main():
    args = parse_args()
    themes_dir = Path(args.themes_dir).expanduser().resolve()

    if args.list_props:
        if not args.input:
            print("Provide a Wallpaper Engine directory with --list-props", file=sys.stderr)
            sys.exit(1)
        list_project_props(Path(args.input).expanduser().resolve())
        return

    if args.css_only:
        if not args.theme_id:
            print("--css-only requires --id <theme-id>", file=sys.stderr)
            sys.exit(1)
        json_path = themes_dir / f"{args.theme_id}.json"
        if not json_path.is_file():
            print(f"Theme not found: {json_path}", file=sys.stderr)
            sys.exit(1)
        theme_obj = json.loads(json_path.read_text(encoding="utf-8"))
        if args.theme_name:
            theme_obj["name"] = args.theme_name
        if args.canvas:
            theme_obj["canvas"] = args.canvas
        if args.accent:
            theme_obj["accent"] = args.accent
        if args.selection:
            theme_obj.setdefault("colors", {})["terminalSelection"] = args.selection
        existing = parse_existing_css_settings(theme_obj.get("css", ""))
        wp_opacity = existing["opacity"] if args.opacity is None else args.opacity
        wp_blur = existing["blur"] if args.blur is None else args.blur
        wp_brightness = existing["brightness"] if args.brightness is None else args.brightness
        wp_saturate = existing["saturate"] if args.saturate is None else args.saturate
        clean_context_strip = (
            existing["clean_context_strip"]
            if args.keep_context_strip is None
            else not args.keep_context_strip
        )
        header_style = existing["header_style"] if args.header_style is None else args.header_style
        theme_obj["css"] = build_css(
            wp_opacity=wp_opacity,
            wp_blur=wp_blur,
            wp_brightness=wp_brightness,
            wp_saturate=wp_saturate,
            clean_context_strip=clean_context_strip,
            header_style=header_style,
        )
        write_theme_json_atomic(themes_dir, args.theme_id, theme_obj)
        print(f"[{args.theme_id}] Updated CSS/colors -> {json_path}")
        t3_bin = shutil.which("t3")
        if args.activate and t3_bin:
            subprocess.run([t3_bin, "theme", "set", args.theme_id], check=True)
        return

    if not args.input:
        print("Error: input path is required (or use --css-only --id <theme-id>).", file=sys.stderr)
        sys.exit(1)

    src = Path(args.input).expanduser().resolve()
    if not src.exists():
        print(f"Input not found: {src}", file=sys.stderr)
        sys.exit(1)

    # Infer default name & id
    default_title = src.stem
    project_meta = {}
    if src.is_dir() and (src / "project.json").is_file():
        project_meta = json.loads((src / "project.json").read_text(encoding="utf-8"))
        default_title = project_meta.get("title") or src.name

    theme_name = args.theme_name or re.sub(r"\s*\[.*?\]\s*", " ", default_title).strip() or default_title
    theme_id = args.theme_id or slugify(theme_name)
    if theme_id in RESERVED_IDS:
        print(f"Error: '{theme_id}' is a reserved T3 Code theme ID. Pass --id <other>.", file=sys.stderr)
        sys.exit(1)

    delay_ms = max(16, int(round(1000.0 / args.fps)))
    loop_frames = max(1, int(round(args.duration * args.fps)))
    raw_frames_needed = loop_frames + max(0, args.overlap)
    max_bytes = int(args.max_mb * 1024 * 1024)
    webp_out = themes_dir / f"{theme_id}.webp"
    themes_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="t3wp-") as tmp:
        tmp_dir = Path(tmp)
        frames_dir = tmp_dir / "frames"
        frames_dir.mkdir()

        # Case 1: Static image
        if src.is_file() and src.suffix.lower() in IMAGE_EXTS:
            print(f"[{theme_id}] Static image input: {src.name}")
            im = Image.open(src).convert("RGB")
            im.thumbnail((args.width * 2, args.height * 2), Image.Resampling.LANCZOS)
            tmp_webp = webp_out.with_suffix(".tmp.webp")
            im.save(tmp_webp, format="WEBP", quality=args.quality, method=4)
            os.replace(tmp_webp, webp_out)
            palette = extract_palette([str(src)])
            size_mb = webp_out.stat().st_size / (1024 * 1024)
            print(f"[{theme_id}] Saved static WebP -> {webp_out} ({size_mb:.2f} MB)")

        else:
            # Resolve Wallpaper Engine directory vs direct video/GIF
            frames = []
            if src.is_dir():
                wp_type = str(project_meta.get("type", "")).lower()
                wp_file = project_meta.get("file", "")
                if wp_type == "video" and wp_file and (src / wp_file).is_file():
                    media_file = src / wp_file
                    print(f"[{theme_id}] Wallpaper Engine video detected -> {media_file.name}")
                    frames = extract_frames_from_media(
                        media_file, frames_dir, args.fps, raw_frames_needed, args.width, args.height, args.start
                    )
                elif (src / "scene.pkg").is_file() or wp_type == "scene":
                    props = detect_clean_widget_props(src / "project.json") if args.clean_widgets else {}
                    props.update(json.loads(args.props or "{}"))
                    print(f"[{theme_id}] Rendering scene.pkg ({raw_frames_needed} frames @ {args.fps}fps)...")
                    if props:
                        print(f"[{theme_id}] User props: {json.dumps(props)}")
                    node_bin = shutil.which("node")
                    if not node_bin:
                        raise RuntimeError("Node.js is required to render Wallpaper Engine scene.pkg files.")
                    cmd = [
                        node_bin,
                        str(CAPTURE_SCENE_JS),
                        "--wp-dir", str(src),
                        "--out-dir", str(frames_dir),
                        "--frames", str(raw_frames_needed),
                        "--fps", str(args.fps),
                        "--width", str(args.width),
                        "--height", str(args.height),
                        "--warmup", str(args.warmup),
                        "--props", json.dumps(props),
                    ]
                    if args.chrome:
                        cmd += ["--chrome", args.chrome]
                    if args.webwallgl:
                        cmd += ["--webwallgl", args.webwallgl]
                    subprocess.run(cmd, check=True)
                    frames = list_frames(frames_dir)
                else:
                    raise RuntimeError(f"Unsupported Wallpaper Engine folder (type={wp_type!r}) in {src}")
            elif src.is_file() and (src.suffix.lower() in VIDEO_EXTS or src.suffix.lower() == ".gif"):
                print(f"[{theme_id}] Extracting frames from {src.name} @ {args.fps}fps...")
                frames = extract_frames_from_media(
                    src, frames_dir, args.fps, raw_frames_needed, args.width, args.height, args.start
                )
            else:
                raise RuntimeError(f"Unsupported input format: {src}")

            if not frames:
                raise RuntimeError("No frames were captured/extracted.")

            print(f"[{theme_id}] Extracting palette from {len(frames)} frames...")
            palette = extract_palette(frames)

            looped = make_seamless_loop(frames, tmp_dir / "seamless", overlap=args.overlap)
            print(f"[{theme_id}] Seamless loop: {len(frames)} raw -> {len(looped)} looped frames (overlap={args.overlap})")
            encode_animated_webp(looped, webp_out, delay_ms=delay_ms, start_quality=args.quality, max_bytes=max_bytes)

    theme_obj = {
        "name": theme_name,
        "appearance": "dark",
        "canvas": args.canvas or palette["canvas"],
        "accent": args.accent or palette["accent"],
        "colors": {
            "terminalSelection": args.selection or palette["terminalSelection"],
        },
        "css": build_css(
            wp_opacity=0.28 if args.opacity is None else args.opacity,
            wp_blur="1.5px" if args.blur is None else args.blur,
            wp_brightness=0.88 if args.brightness is None else args.brightness,
            wp_saturate=1.12 if args.saturate is None else args.saturate,
            clean_context_strip=True if args.keep_context_strip is None else not args.keep_context_strip,
            header_style="transparent" if args.header_style is None else args.header_style,
        ),
    }

    json_path = write_theme_json_atomic(themes_dir, theme_id, theme_obj)
    print(f"[{theme_id}] Palette: canvas={theme_obj['canvas']} accent={theme_obj['accent']}")
    print(f"[{theme_id}] Published -> {json_path}")

    if args.activate:
        t3_bin = shutil.which("t3")
        if t3_bin:
            subprocess.run([t3_bin, "theme", "set", theme_id], check=True)
        else:
            print("Note: `t3` CLI not found in PATH; select the theme in Settings -> Appearance.")


if __name__ == "__main__":
    main()
