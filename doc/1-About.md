# Toucan Translation Lens

**CloudCanopy.net**

---

## 1. The problem and product vision

Entertainment from Japan, South Korea, and China—RPGs, indie games, emulators, manga, and digital publications—continues to grow worldwide, yet language barriers remain high. Machine translation itself is largely a solved problem, and specialist tools (memory hookers for visual novels, script extractors, custom OCR pipelines) already exist.

The real gap is usability, visual polish, and universal compatibility. Memory hooks excel inside dedicated visual novel suites with years of engine-specific reverse engineering, yet they break across updates, fail on emulators, menus, textures, and unhookable game engines, and demand technical setup that excludes everyday users. Manga, scanned documents, and spontaneous on-screen media have no accessible text stream at all.

Optical Character Recognition (OCR) is the universal fallback: it is inherently less exact than direct text extraction, but it works on anything visible on screen. ToucanTL focuses on making OCR-based translation effortless, fast, and reliable—a tool that simply sees the screen and translates, while keeping its core pipeline decoupled so additional text sources (documents, web pages, or direct text hooks) can plug in later.

---

## 2. Core design principles

- **Zero-friction user experience:** An everyday user should download a single installer, pick languages, select a screen area or hit a hotkey, and read translations without touching a terminal, game hooks, or complex scripts.

- **Windows-first product, Linux-native development:** Most PC gamers and manga readers are on Windows, so Windows 10/11 compatibility, native capture, and crisp overlays are primary product requirements. Development currently happens on Linux (Wayland), so OS-specific window, hotkey, capture, and keyring code stays cleanly isolated behind platform adapters so both platforms build and run cleanly.

- **Local-first by default, vision-capable when needed:** Screen capture, cropping, frame diffing, and baseline OCR run locally in memory. Sending cropped screenshots directly to a multimodal Vision LLM is supported strictly as an opt-in provider mode for stylized fonts, vertical manga, or complex game HUDs where local OCR struggles.

- **Predictable real-time pipeline:** Translation sessions enforce bounded queues, newest-line priority, cancellation, and stale-response rejection so fast dialogue never stalls or displays out of order.

- **Context done carefully:** LLM context improves tone, pronouns, and character consistency, but games are non-linear (users reload saves, open backlogs, and jump between scenes). Context therefore stays optional, bounded, session-scoped, user-inspectable, and paired with user-confirmed glossary notes rather than autonomous AI memory.

- **Pluggable providers with a managed path for non-technical users:** Power users can bring their own API keys (BYOK) or point ToucanTL at a local OpenAI-compatible server (such as Ollama or LM Studio). For everyday users who do not want to manage provider accounts and API keys, a later phase introduces a cloud-agnostic ToucanTL API Gateway offering a lightweight free tier and low-margin prepaid credits.

---

## 3. Product roadmap at a glance

ToucanTL is built in deliberate stages so each phase yields a shippable, testable product before adding infrastructure complexity.

### Phase 1: Desktop Client (BYOK and local engines)

Deliver a fast, reliable desktop application (Tauri v2 UI/overlay shell + bundled Python engine CLI) for Windows and Linux Wayland:

- On-demand hotkey snip/capture with in-place bounding-box overlays (primary display mode) for manga pages, RPG menus, HUDs, and on-screen text.
- Continuous region watch (with in-place or optional floating subtitle lens) for recurring game dialogue boxes and subtitles.
- Docked/second-monitor panel for source/translation inspection, history, accessibility, and strict Wayland fallback.
- Local OCR and text/bubble detection in Python (ONNX Runtime models such as PaddleOCR/RapidOCR and optional manga bubble detectors, plus Windows native OCR on Windows) alongside opt-in Vision LLM translation.
- Cloud BYOK providers (LLM and traditional MT), local traditional MT, and local LLM integration via standard OpenAI-compatible HTTP endpoints (without bundling PyTorch or heavy LLM runtimes inside the app).

### Phase 2: Managed Cloud API Gateway

Once the desktop client is validated with users, deploy an independent, cloud-agnostic API Gateway (provisioned via Terraform and run with Docker Compose, initially targeting Oracle Cloud Always Free ARM infrastructure):

- Authenticates desktop clients and routes translation requests to upstream providers without exposing keys in the client binary.
- Provides a sustainable lightweight free tier backed by server-side caching, strict rate limits, and lightweight MT or capped low-cost models.
- Supports low-margin prepaid credit packs billed through a Merchant of Record so everyday users can translate without managing external API keys.

### Phase 3: Documents and future ecosystem

Extend the same translation core and gateway to adjacent workflows without compromising the desktop client:

- **Document and manga reader mode:** Direct image, CBZ, and PDF translation reusing the bounding-box OCR, in-place overlay, and glossary pipeline.
- **Browser extension:** DOM and image translation for web pages backed by the same translation/glossary API.
- **Localization assistance tools:** Longer-term tooling (glossaries, consistency checks, batch export) built on top of the proven translation and context layer.

---

## 4. Explicit scope boundaries for v1

To ship a high-quality first release rather than stalling on breadth, the following are explicitly outside v1 scope:

- **Process memory hooking and DirectX/Vulkan DLL injection:** ToucanTL does not compete with veteran memory-hooking suites (such as LunaTranslator or Textractor) at game-engine reverse engineering, and never injects into game processes (avoiding anti-cheat bans and antivirus false positives). It targets Windowed and Borderless Fullscreen apps via OS capture and clean visual OCR—which still handles casual dialogue boxes decently while excelling on manga, menus, emulators, and unhookable games.
- **Bundling PyTorch, CUDA, or multi-GB LLM weights inside the installer:** The base desktop installer stays lean (~100–150 MB). Offline translation uses an optional one-click download of a standalone `llama-server` binary plus `Hy-MT3-1.8B-Q4_K_M.gguf` (Apache 2.0, CPU default or optional Vulkan GPU) into app data; external local servers (Ollama, LM Studio, `llama-server`) and Cloud BYOK remain supported over the same HTTP protocol.
- **Built-in text-to-speech synthesis:** Screen-reader accessibility is supported cleanly in the UI, while dedicated TTS remains external.
- **Cloud Gateway, accounts, and billing in v1:** Documented now so client provider interfaces stay compatible, but implemented in Phase 2 after validating the desktop client.
- **Browser extensions and localization team suites:** Kept strictly in Phase 3+.
