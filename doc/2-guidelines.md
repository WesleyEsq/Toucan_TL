# Engineering and documentation guidelines

These guidelines keep the ToucanTL codebase (Tauri v2 shell, Python engine CLI, and Phase 2 gateway), infrastructure configs, and documentation consistent, modular, and straightforward for both humans and coding agents to work in.

---

## 1. Version control and commits

Commit small, cohesive changes frequently. Commit titles start with an action tag in brackets (`[add]`, `[Mod]`, `[fix]`, or `[del]`), followed by a short description of what changed.

Keep desktop shell changes (`apps/desktop/`), Python engine changes (`apps/engine/`), cloud gateway changes, and infrastructure definitions cleanly separated in commits when practical. Never commit API keys, `.env` secrets, Terraform state files, ONNX model binaries, or personal capture fixtures.

---

## 2. Python engine guidelines (`apps/engine/`)

- **Separate pure core logic from OS and I/O adapters:** Pipeline gating, coordinate geometry, reading-order sorting, interior-mode color sampling, OCR post-processing, text stability, session sequencing, prompt assembly, and context bounds belong in `core/` with zero OS APIs or network calls.
- **Use Pythonic structural ports (`typing.Protocol`):** Define lightweight protocols (`CaptureSource`, `TextDetector`, `TextRecognizer`, `OcrPipeline`, `TranslationProvider`, `GlossaryRepository`, `SecretStore`, `Clock`) instead of heavy ABC inheritance trees. Keep OS-specific capture or native OCR adapters inside dedicated adapter modules.
- **Keep the CLI and stdio transport thin:** `cli/` parses subcommands (`serve`, `ocr`, `bench`) and delegates to services. In persistent `serve` mode, read newline-delimited JSON commands on `stdin`, write JSON responses/events on `stdout`, and send all diagnostics strictly to `stderr` so protocol framing is never corrupted.
- **Never block the `asyncio` event loop:** Run CPU-bound OCR inference, image diffing, and decoding inside `asyncio.to_thread()` (or a bounded worker executor) so cancellation and UI events stay responsive.
- **Handle errors explicitly and protect secrets:** Use typed domain exceptions mapped to structured error codes at the stdio boundary. Wrap credentials in redacted secret types (never log raw keys, OCR text, prompts, or frames in default logs).
- **Keep async time deterministic:** Inject a `Clock` protocol so debounce windows, retries, and timeouts test deterministically in `pytest`/`unittest` without real `sleep()` calls.
- **Keep packaging lean:** Manage dependencies with `uv` (pinned Python 3.12+ and lockfile). Stay on `onnxruntime` and lightweight imaging libraries (`Pillow` / `opencv-python-headless`); never pull PyTorch or CUDA into the default desktop engine bundle.

---

## 3. Tauri shell and frontend guidelines (`apps/desktop/`)

- **Own OS windowing, overlays, hotkeys, and sidecar lifecycle in Rust:** Keep `src-tauri/` focused on native window management (transparent click-through overlays, `WDA_EXCLUDEFROMCAPTURE` on Windows), global hotkeys, and supervising the persistent Python `toucantl-engine serve` subprocess. Isolate OS-specific code inside `platform/` (`windows.rs` / `linux.rs`).
- **Keep Tauri command handlers thin:** Validate inputs, dispatch OS window actions or forward typed JSON envelopes to the Python sidecar, and map errors cleanly. Avoid `.unwrap()` or `.expect()` in runtime paths.
- **Keep the React Web UI declarative:** The frontend renders state snapshots and overlay blocks emitted by the Python engine (relayed by Tauri) and invokes narrow commands. Never store raw API keys in `localStorage` or duplicate pipeline ordering rules in TypeScript.
- **Keep contracts synchronized:** Mirror or generate TypeScript payload types directly from the Python engine protocol schemas and Rust OS command payloads so contracts cannot silently drift.
- **Keep components accessible and legible:** Maintain keyboard navigation, amber focus rings, semantic ARIA roles, clean layout reflow up to 200% zoom, and flat, solid, high-contrast themes without decorative animations or gradients (see [9-UI-Design-Direction.md](9-UI-Design-Direction.md)).

---

## 4. Automated quality gates

Every commit or pull request must pass the baseline automated checks before merge (see [7-Testing-strategy.md](7-Testing-strategy.md) for the full Hybrid TDD workflow and Definition of Done):

- Python engine: `ruff check`, `ruff format --check`, static type check (`pyright` / `mypy`), and offline `pytest` / `unittest` suite
- Rust Tauri shell: `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, and `cargo test --lib`
- Frontend: `npm run typecheck` (`tsc --noEmit`) and `npm run build`
- Windows target compilation check in CI so Linux-only development never silently breaks `#[cfg(target_os = "windows")]` shell adapters

---

## 5. Module sizing and commenting

- **Treat ~300 lines as a review signal:** If a Python module, Rust file, or TypeScript component grows past roughly 300 lines, check whether it has taken on multiple responsibilities. Keep cohesive state machines together rather than fragmenting code artificially.
- **Document intent, not syntax:** Write docstrings/doc comments for public protocols, CLI commands, and non-obvious domain rules. Avoid comments that simply restate the code.
- **Use short side comments only for subtle constraints:** For example, explaining a Win32 flag requirement, Wayland compositor quirk, or stdout framing invariant.

---

## 6. Dependencies and infrastructure hygiene

- **Vet dependencies before adding them:** Check maintenance health, license compatibility, bundle size impact, and Windows + Linux wheel/binary availability before introducing a Python package, crate, or npm dependency.
- **Pin versions:** Commit lockfiles (`uv.lock` / `Cargo.lock` / `package-lock.json` / `.terraform.lock.hcl`) and pin container base image tags in Dockerfiles and `docker-compose.yml`.
- **Keep cloud infrastructure modular:** Isolate cloud-provider Terraform definitions (such as `infra/oci/`) from application runtime configs (`docker-compose.yml`) so moving providers never requires rewriting application code.

---

## 7. Keeping documentation readable

External documentation inside `doc/` is the single source of truth for both people and AI sessions across conversations:

1. **Use plain, direct technical prose:** Connect points cleanly without chatty filler or repetitive boilerplate disclaimers.
2. **Avoid noisy formatting:** Do not scatter inline backticks on ordinary words, overuse bold or italics, or build wide tables that break in plain-text editors.
3. **Give structure breathing room:** Leave blank lines between headings, paragraphs, and lists.
4. **Say each rule once:** Place a decision in the document where it belongs and link to it elsewhere instead of duplicating it.
5. **Keep files focused:** Around 150 to 250 lines is a good ceiling before splitting a document by concern.
6. **Keep docs synchronized with decisions:** Update the relevant doc whenever an architecture boundary, provider capability, platform policy, or threat model changes.
