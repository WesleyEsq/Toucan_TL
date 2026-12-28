# Testing

Automated tests are designed to run offline with no API keys, no downloaded OCR models, and no live display server.

## Automated checks (CI)

CI runs the following jobs on every push and pull request (see `.github/workflows/ci.yml`):

### Python engine (`apps/engine`)

```bash
ruff check src tests
ruff format --check src tests
pyright
pytest -v
```

Test coverage includes:

- Core types, geometry, reading-order sorting, and frame gating (`FrameGate`)
- OCR post-processing and model path/hash utilities
- Prompt assembly, LRU text cache, and `TranslationSession` ordering/cancellation
- `OpenAiCompatProvider` and `llama-server` sidecar command/lifecycle handling (mocked)
- Streaming downloader, Wayland portal metadata/PPM parsing, watch loop, and NDJSON stdio protocol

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

Frontend unit tests (`src/contrast.test.ts`) cover color contrast selection, box reflow, and font sizing. Rust tests cover sidecar protocol decoding and platform helpers.

### Windows CI check

GitHub Actions runs Python engine tests, frontend build, `cargo clippy --all-targets -- -D warnings`, and `cargo test --lib` on `windows-latest` so Windows compilation does not break while developing on Linux.

## Local OCR benchmarking

With optional OCR dependencies installed (`pip install -e ".[ocr]"`), run OCR latency and memory benchmarks directly against a local image or directory:

```bash
toucantl-engine ocr path/to/image.png --lang ja
toucantl-engine bench path/to/samples/ --lang ja --runs 3
```

## Manual desktop checklist

Run before releases or after changing capture/overlay code:

1. **Portal permission and recovery:** Deny, cancel, close the captured window, and restart watching; verify clean pause and reconnect.
2. **Overlay click-through:** Confirm mouse clicks pass through the overlay by default and re-lock properly after moving/resizing.
3. **Placement and DPI:** Verify monitor and window placement at 100%, 125%, 150%, and 200% scaling.
4. **Provider switching:** Switch between `ocr_only`, `builtin_hymt3`, `local_openai`, and `cloud_byok`; verify pending requests cancel and no responses bleed across providers.
5. **Process cleanup:** Close the desktop app while watching and verify neither `toucantl-engine` nor `llama-server` stays running.
6. **Secret hygiene:** Check `settings.json` and stderr logs after using a cloud API key to confirm no key or captured text appears.
