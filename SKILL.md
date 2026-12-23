---
name: t3code-animated-themes
description: Convert Wallpaper Engine scenes (`scene.pkg`), videos (`.mp4`/`.webm`), GIFs, or static images into native animated WebP environment themes for T3 Code with automatic WCAG palette extraction, seamless looping, and tunable opacity/blur CSS — with zero changes to T3 Code's source code.
---

# T3 Code Animated Themes (`t3wp`)

Use this skill whenever the user wants to turn a Wallpaper Engine workshop item, video, GIF, or image into an animated background theme for T3 Code, or tweak the opacity/blur/colors of an existing animated theme.

## Requirements

- Python 3.10+ with `Pillow` (`pip install -r requirements.txt`)
- `img2webp` (`brew install webp` / `sudo apt install webp`)
- `ffmpeg` (for video/GIF inputs)
- Node.js 18+ + `npm install` (installs `webwallgl`) + Chrome/Chromium (only needed for Wallpaper Engine `scene.pkg` files)

## Agent Workflow

### 1. Inspect Wallpaper Engine properties first (for `scene.pkg` folders)

Before rendering a Wallpaper Engine scene folder (e.g., `steamapps/workshop/content/431960/<id>`), check its properties so you know if it supports time-of-day, character toggles, or widgets:

```bash
python3 scripts/t3wp.py --list-props /path/to/wallpaper_folder
```

By default, `--clean-widgets` automatically hides frozen clocks, dates, and "Now Playing" media widgets. If the user wants a specific variant (e.g., Night or Sunset), pass it via `--props '{"timeofday":"2"}'`.

### 2. Generate and publish the theme

```bash
python3 scripts/t3wp.py /path/to/wallpaper_or_video \
  --fps 15 \
  --duration 5.33 \
  --overlap 16 \
  --opacity 0.28 \
  --blur 1.5px \
  --activate
```

What this does automatically:
- Renders `scene.pkg` at exact **1.0x** speed via a deterministic virtual clock in headless Chromium (`postProcessing: "high"`), or extracts frames directly via `ffmpeg` for videos/GIFs.
- Applies a smoothstep crossfade (`--overlap`) so the loop has no hard jump.
- Encodes an Animated WebP (`-lossy`) and automatically steps down quality if needed to stay safely under T3 Code's **16 MB** background image limit.
- Extracts a dark palette (`canvas`, `accent`, `terminalSelection`) with WCAG contrast >= 5.5.
- Writes `<id>.webp` and `<id>.json` atomically into `~/.t3/userdata/themes/` (with clean `:root` CSS controls and transparent `[data-slot="composer-context-strip"]`).
- Activates the theme immediately when `--activate` is passed (`t3 theme set <id>`).

### 3. Fast tuning without re-rendering (`--css-only`)

If the user asks to change opacity, blur, brightness, saturation, header style (`--header-style solid|glass|transparent`), or palette colors after seeing the theme, **do not re-render the WebP** — update the theme JSON in 0.1s with `--css-only` (omitted flags preserve existing settings):

```bash
python3 scripts/t3wp.py --css-only --id persona3-reload \
  --opacity 0.22 \
  --blur 2px \
  --brightness 0.85 \
  --header-style glass \
  --activate
```

### 4. Recovery

To revert to T3 Code's default built-in theme at any time:

```bash
t3 theme set t3-chat
```
