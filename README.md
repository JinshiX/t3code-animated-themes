# T3 Code Animated Themes (`t3wp`)

Turn **Wallpaper Engine** scenes (`scene.pkg`), videos (`.mp4`, `.webm`, `.mov`), GIFs, or static images into native **Animated WebP** environment themes for [T3 Code](https://github.com/pingdotgg/t3code) — with **zero changes to T3 Code's source code**, so your themes survive every update.

![Persona 3 Reload animated theme running in T3 Code](assets/preview.gif)

*(Full 24-bit 1080p video: [`assets/preview.mp4`](assets/preview.mp4).)*

## Features

- **No core patches**: uses T3 Code's native [environment themes](https://github.com/pingdotgg/t3code/blob/main/docs/user/appearance.md#environment-themes) (`~/.t3/userdata/themes/`).
- **Wallpaper Engine + Video + GIF + Image**: renders `scene.pkg` via [`webwallgl`](https://github.com/oneincase/webwallgl) or extracts frames directly from videos/GIFs.
- **Auto-clean widgets**: automatically hides frozen clocks, dates, and "Now Playing" overlays from Wallpaper Engine `project.json`.
- **Seamless looping & auto-sizing**: smoothstep crossfade between loop edges and automatic WebP compression to stay under T3 Code's 16 MB limit.
- **Automatic dark palette**: extracts a harmonious dark `canvas` and high-contrast `accent` directly from your wallpaper.
- **Readable by default**: places the wallpaper behind the conversation with tunable `:root` CSS variables (`--wp-opacity`, `--wp-blur`, `--wp-brightness`, `--wp-saturate`), a subtle vignette, and a clean transparent composer footer.
- **Agent-ready**: includes [`SKILL.md`](SKILL.md) so coding agents can build and tweak themes for you.

## Installation

```bash
git clone https://github.com/JinshiX/t3code-animated-themes.git
cd t3code-animated-themes

# Python dependency
pip install -r requirements.txt

# Animated WebP encoder
brew install webp        # macOS / Linuxbrew
# sudo apt install webp  # Debian / Ubuntu

# Optional: only needed for Wallpaper Engine `scene.pkg` scenes
npm install
```

> Also requires `ffmpeg` for video/GIF inputs, and Chrome/Chromium (or Playwright Chromium) for `scene.pkg` scenes.

## Usage

### Wallpaper Engine `scene.pkg` folder

```bash
# Optional: inspect configurable properties (e.g. timeofday, character)
python3 scripts/t3wp.py --list-props /path/to/workshop/431960/3151551777

# Generate, publish, and activate
python3 scripts/t3wp.py /path/to/workshop/431960/3151551777 \
  --id persona3-reload \
  --name "Persona 3 Reload" \
  --props '{"timeofday":"0"}' \
  --opacity 0.28 \
  --activate
```

### Video, GIF, or static image

```bash
python3 scripts/t3wp.py ~/Videos/loop.mp4 \
  --fps 15 \
  --duration 6 \
  --opacity 0.25 \
  --activate
```

### Instant CSS / opacity tuning (no re-render)

```bash
python3 scripts/t3wp.py --css-only \
  --id persona3-reload \
  --opacity 0.22 \
  --blur 2px \
  --brightness 0.85 \
  --activate
```

## CLI Options

| Flag | Default | Description |
| --- | --- | --- |
| `--id <id>` | *auto* | Theme ID (filename in `~/.t3/userdata/themes/`) |
| `--name <name>` | *auto* | Display name in T3 Code Appearance settings |
| `--fps <n>` | `15` | Capture & playback frame rate |
| `--duration <sec>` | `5.33` | Final loop duration in seconds |
| `--overlap <frames>` | `16` | Crossfade overlap frames (`0` disables) |
| `--width`, `--height` | `1280`, `720` | Output resolution |
| `--quality <1-100>` | `76` | Starting WebP quality (auto-reduces if > `--max-mb`) |
| `--max-mb <mb>` | `15.2` | Max file size in MB (T3 Code limit is 16 MB) |
| `--opacity <0-1>` | `0.28` | Wallpaper opacity behind the conversation |
| `--blur <css>` | `1.5px` | CSS blur filter applied to the wallpaper |
| `--brightness <n>` | `0.88` | CSS brightness multiplier |
| `--saturate <n>` | `1.12` | CSS saturation multiplier |
| `--canvas`, `--accent` | *auto* | Manual hex color overrides |
| `--props <json>` | `{}` | Wallpaper Engine `userProps` JSON overrides |
| `--clean-widgets` / `--no-clean-widgets` | enabled | Auto-hide clock/date/media widgets from `project.json` |
| `--list-props` | off | List all configurable properties of a Wallpaper Engine folder |
| `--css-only` | off | Update CSS/colors of an existing theme without re-rendering WebP |
| `--header-style <mode>` | `transparent` | Top chat header style: `transparent` (wallpaper extends to top edge), `glass` (frosted over wallpaper), or `solid` |
| `--keep-context-strip` | off | Keep T3 Code's default opaque background under the composer |
| `--activate` | off | Run `t3 theme set <id>` after publishing |

## Use as an Agent Skill

Point your coding agent (T3 Code, Claude Code, Codex, Antigravity, etc.) to this repo's [`SKILL.md`](SKILL.md) and ask:

> *"Turn `/path/to/wallpaper` into a T3 Code theme with medium opacity and activate it."*

## License

MIT
