# Engineering and documentation guidelines

These guidelines keep the ToucanTL codebase, infrastructure configs, and documentation consistent, modular, and straightforward for both humans and coding agents to work in.

---

## 1. Version control and commits

Commit small, cohesive changes frequently. Commit titles start with an action tag in brackets (`[add]`, `[Mod]`, `[fix]`, or `[del]`), followed by a short description of what changed.

Keep desktop client changes, cloud gateway changes, and infrastructure definitions cleanly separated in commits when practical. Never commit API keys, `.env` secrets, Terraform state files, or personal capture fixtures.

---

## 2. Rust backend guidelines (Tauri core and gateway)

- **Separate pure core logic from OS and I/O adapters:** Pipeline gating, text stability, session sequencing, prompt assembly, context bounds, and usage calculation belong in pure modules that run with zero OS APIs or network calls.
- **Isolate platform code behind traits:** Screen capture, overlay window controls, native OCR, global hotkeys, and credential storage sit behind Rust traits with platform implementations gated by `#[cfg(target_os = "windows")]` and `#[cfg(target_os = "linux")]`. Keep `#[cfg]` platform flags strictly inside `platform/`, never scattered through `core/` or `commands/`.
- **Wire dependencies at the Composition Root:** Construct concrete OS adapters, pooled HTTP clients (`reqwest`), and repositories once at startup (`lib.rs` / `main.rs`) and inject them downward via traits rather than instantiating I/O handles inside domain modules.
- **Keep Tauri command handlers thin:** IPC commands validate input, invoke a service/session method, and map typed domain errors to serializable UI errors. Do not embed capture loops or HTTP retries inside command handlers.
- **Handle errors explicitly:** Use structured error enums (`thiserror` in libraries/core, explicit user-facing error codes at the UI boundary). Avoid `.unwrap()` or `.expect()` in runtime paths where capture streams, OCR models, or network calls can fail.
- **Protect secrets at the type level:** Wrap API keys and gateway tokens in `secrecy::SecretString` so secrets are zeroed on drop and cannot accidentally appear in `Debug` output or error logs.
- **Use structured tracing with privacy redaction:** Instrument pipeline latency spans (`tracing`) with `session_id`, `seq_id`, and timing metrics while skipping OCR text, prompts, and credentials from default logs.
- **Keep async time deterministic:** Inject a `Clock` trait (and use `tokio::time::pause()` in async tests) so debounce windows, retries, and timeouts test deterministically without real sleeps.
- **Manage concurrency intentionally:** Use bounded channels (`tokio::sync::watch` / `mpsc`) and `CancellationToken` so slow OCR or network stalls never cause unbounded memory growth.
- **Avoid over-abstraction:** Skip deep OOP inheritance hierarchies, global mutable singletons, and unnecessary traits around trivial data structs that do not cross an I/O or OS boundary.

---

## 3. Frontend guidelines (TypeScript / Web UI)

- **Keep the UI declarative and thin:** The frontend renders state snapshots and events emitted by the Rust core; it does not run translation ordering logic, store raw API keys in `localStorage`, or duplicate business rules.
- **Generate IPC types from Rust:** Use `tauri-specta` or `ts-rs` to derive TypeScript types directly from Rust `serde` payloads so backend and frontend contracts cannot silently drift.
- **Keep components small and accessible:** Extract reusable UI components when they have an independent role (lens overlay, bounding-box layer, region selector, glossary editor). Maintain keyboard navigation, focus indicators, semantic ARIA roles, and clean layout reflow up to 200% zoom.
- **Keep visual styling plain and legible:** Prefer flat, solid, high-contrast themes without decorative animations or heavy gradients, especially over live game footage.

---

## 4. Automated quality gates

Every commit or pull request must pass the baseline automated checks before merge (see [7-Testing-strategy.md](7-Testing-strategy.md) for the full Hybrid TDD workflow and Definition of Done):

- `cargo fmt --check` and `cargo clippy --all-targets -- -D warnings`
- `cargo test` (offline unit, contract, and pipeline suites)
- Frontend type-check (`tsc --noEmit`), lint, and unit tests
- Windows target compilation check in CI so Linux-only development never silently breaks `#[cfg(target_os = "windows")]` adapters

---

## 5. Module sizing and commenting

- **Treat ~300 lines as a review signal:** If a Rust file or TypeScript component grows past roughly 300 lines, check whether it has taken on multiple responsibilities. Keep cohesive state machines together rather than fragmenting code artificially.
- **Document intent, not syntax:** Write doc comments (`///` in Rust, JSDoc in TypeScript) for public traits, commands, and non-obvious domain rules. Avoid comments that simply restate the code.
- **Use short side comments only for subtle constraints:** For example, explaining a Win32 flag requirement, Wayland compositor quirk, or race-condition guard.

---

## 6. Dependencies and infrastructure hygiene

- **Vet dependencies before adding them:** Check maintenance health, license compatibility, binary size impact, and Windows + Linux cross-platform support before introducing a crate or npm package.
- **Pin versions:** Commit lockfiles (`Cargo.lock`, frontend lockfile, `.terraform.lock.hcl`) and pin container base image tags in Dockerfiles and `docker-compose.yml`.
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
