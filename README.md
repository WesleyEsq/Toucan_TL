# ToucanTL

Desktop screen translator for Japanese, Korean, and Chinese games, emulators, and manga. Captures screen regions, runs local OCR, and displays translated text in a transparent in-place overlay.

> **Status:** Early development (`v0.1.0`). Linux (Wayland) supports capture, OCR, and translation. Native Windows capture, OCR, and overlay adapters are not implemented yet.

## Features

- Screen and window capture via `xdg-desktop-portal` and PipeWire (Linux Wayland)
- Local OCR using ONNX models via `rapidocr` (no PyTorch dependency)
- Click-through, always-on-top transparent overlay rendered in place
- Translation via any OpenAI-compatible HTTP endpoint (Ollama, LM Studio, or BYOK APIs)
- Optional managed local `llama-server` running `Hy-MT3-1.8B-Q4_K_M` (CPU or optional Vulkan GPU)
- Standalone CLI for running OCR and benchmarks on image files
- API keys stored in the OS keyring

## Platform support

| Platform | Capture | Overlay | OCR | Status |
| --- | --- | --- | --- | --- |
| Linux (Wayland) | `xdg-desktop-portal` + PipeWire | Transparent Tauri window | ONNX (`rapidocr`) | Working |
| Windows 10/11 | Planned (`Windows.Graphics.Capture`) | Planned (Win32 flags) | Planned (`Windows.Media.Ocr`) | Stubs only |

## Prerequisites

- **Python** 3.12+
- **Node.js** 22+
- **Rust** toolchain (stable)
- **Linux (Tauri v2):** `libwebkit2gtk-4.1-dev`, `libgtk-3-dev`, `libsoup-3.0-dev`, `librsvg2-dev`, `libssl-dev`, `libayatana-appindicator3-dev`, `patchelf`
- **Linux (Wayland capture):** GStreamer (`gst-launch-1.0`) with `pipewiresrc`

## Build from source

### 1. Python engine

```bash
cd apps/engine
python -m venv .venv
source .venv/bin/activate
pip install -e ".[ocr,wayland,translate,dev]"
```

### 2. Desktop app

```bash
cd apps/desktop
npm ci
npm run tauri dev
```

In development builds, the Tauri host automatically looks for `apps/engine/.venv/bin/toucantl-engine` (or `Scripts/toucantl-engine.exe` on Windows). You can override the path with `TOUCANTL_ENGINE_BIN`, or let packaged builds resolve `toucantl-engine` from `PATH`.

## Usage

1. Launch the desktop app and select a screen or window to capture in the **Live** tab.
2. Open the **Translate** tab and choose a mode (OCR only, managed local `Hy-MT3-1.8B`, external OpenAI-compatible endpoint, or cloud API key).
3. Toggle the overlay visible. It stays click-through by default so input passes through to underlying windows.

The engine CLI can also be run directly from a terminal:

```bash
toucantl-engine status
toucantl-engine ocr path/to/image.png --lang ja
toucantl-engine bench path/to/samples/ --lang ja --runs 3
```

## Configuration and privacy

- Screen capture, frame diffing, and baseline OCR run locally in memory.
- Non-secret preferences are stored in `settings.json`:
  - Linux: `$XDG_CONFIG_HOME/toucantl/settings.json` (defaults to `~/.config/toucantl/settings.json`)
  - Windows: `%APPDATA%\ToucanTL\settings.json`
- API keys are stored in the OS keyring (`SecretService`/`KWallet` on Linux, Credential Manager on Windows).
- Only extracted text is sent to configured external translation endpoints. In `ocr_only`, `builtin_hymt3`, and `local_openai` modes, no text leaves the machine (assuming a local endpoint).

## Development

### Engine (`apps/engine`)

```bash
ruff check src tests
ruff format --check src tests
pyright
pytest -v
```

### Desktop shell (`apps/desktop`)

```bash
npm run typecheck
npm run build
npm test
cd src-tauri
cargo fmt --check
cargo clippy --all-targets -- -D warnings
cargo test --lib
```

## Repository layout

- `apps/desktop/` — Tauri v2 shell (React + TypeScript UI and Rust host)
- `apps/engine/` — Python OCR, capture, and translation engine CLI (`toucantl-engine`)
- `doc/` — Architecture, design, and planning documents

## Known limitations

- Native Windows capture, OCR, click-through overlays, capture exclusion, and global hotkeys are currently stubs.
- No game-process memory hooking or DLL injection (intentional; OCR only).
- No prebuilt installers, Vision-LLM mode, glossary/context database, or managed cloud backend yet.

## Documentation

- [Architecture](doc/architecture.md)
- [Capture and overlays](doc/overlays.md)
- [Testing](doc/testing.md)
- [Security and privacy](doc/security.md)

## License

Apache-2.0 — see [LICENSE](LICENSE).
