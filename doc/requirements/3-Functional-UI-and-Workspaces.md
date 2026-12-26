# Functional requirements: UI, overlays, and workspaces

Status: active baseline. This document specifies the Tauri v2 Web UI across its windows: the first-run setup wizard, main control window, floating subtitle lens, in-place bounding-box overlay, side panel, and region selector. Platform overlay behavior is detailed in [4-Client-and-Overlays.md](../4-Client-and-Overlays.md), and visual language and surface ergonomics live in [9-UI-Design-Direction.md](../9-UI-Design-Direction.md).

---

## 1. First-run setup wizard (`UI-WIZ`)

- **UI-WIZ-1 (Terminal-free onboarding):** On first launch or when required configuration is missing, ToucanTL must launch a guided setup wizard that reaches a working state without command-line flags, manual config edits, or game hooks.

- **UI-WIZ-2 (Focused setup flow):** The wizard must configure:
  - UI display language (English in v1, structured for future localization).
  - Source language (Japanese, Korean, Chinese, etc.) and target language filtered by engine capability.
  - Visual theme preset (plain light, dark, or high-contrast).
  - Translation provider setup—asking only for fields required by the selected mode (BYOK API key, local server URL, or Phase 2 ToucanTL Gateway sign-in).
  - OCR engine selection and one-click download of required ONNX language models if not using Windows native OCR.

- **UI-WIZ-3 (Re-entry and cancellation):** Users must be able to navigate backward between steps, cancel safely, and re-run the wizard later from settings.

---

## 2. Main control window and side panel (`UI-MAIN`)

- **UI-MAIN-1 (Rapid controls):** Users must be able to switch capture source, overlay mode, source/target languages, provider/model, and theme within a few clicks or keystrokes without restarting.

- **UI-MAIN-2 (Session, trigger, and context controls):** The main window must provide clear controls for starting/pausing Continuous Region Watch, triggering On-Demand Hotkey Snip, locking/unlocking click-through overlays, and inspecting, editing, clearing, or disabling rolling context and durable glossaries.

- **UI-MAIN-3 (Source and translation inspection):** The Docked / Side Panel view must show both recognized source OCR text and translated text (plus recent session history) so users can distinguish OCR errors from translation errors, copy text, or add terms to a glossary.

- **UI-MAIN-4 (Actionable status and error feedback):** The UI must clearly display session state (idle, waiting for permission, watching, capturing, translating, paused, error) and explain permission denials, exclusive-fullscreen limitations, rate limits, offline states, or empty gateway credit balances in plain language.

---

## 3. Overlay modes (`UI-OVR`)

- **UI-OVR-1 (In-Place Bounding-Box Overlay — primary default):** A transparent click-through overlay aligned to the captured monitor/window that renders translated text boxes directly over detected OCR block coordinates `(x, y, w, h)` using 100% solid flat default backdrops from quantized interior-mode sampling, collision-clamped horizontal reflow, and automatic text fitting.

- **UI-OVR-2 (Floating Subtitle Lens — secondary / optional):** A minimal, frameless, resizable, translucent window showing the current translated dialogue (with optional source text toggle), configurable font size, background opacity, and plain high-contrast text styling for users who prefer fixed-position subtitles.

- **UI-OVR-3 (Click-through safety and recovery):** When click-through is enabled on the Subtitle Lens or In-Place Overlay, mouse clicks must reach the underlying game or reader. Users must always be able to unlock, dismiss (`Escape` for snip overlays), reposition, or close overlays via global hotkey or the main control window so an overlay can never become unreachable.

- **UI-OVR-4 (Universal fallback and fullscreen guidance):**
  - The Docked / Side Panel must work on every supported Windows and Linux environment.
  - If a Linux Wayland compositor restricts global overlay positioning or click-through, ToucanTL must fall back to the Side Panel cleanly and explain the compositor limitation.
  - On Windows, if a user captures an exclusive-fullscreen game where standard overlays cannot stack on top, the UI must explain switching the game to Borderless Windowed or using a second monitor.

---

## 4. Region selector and hotkeys (`UI-REG`)

- **UI-REG-1 (Frame-aligned region selection):** Users must be able to drag or adjust a rectangular crop area mapped cleanly to the captured stream (monitor or window), or select the full source in one action.

- **UI-REG-2 (Global hotkeys and keyboard operation):** Users must be able to configure global hotkeys for On-Demand Snip, Full-Screen Translate, Pause/Resume Continuous Watch, and Toggle Click-Through Lock. Region confirmation, adjustment, and cancellation (`Escape`) must work via both pointer and keyboard.

---

## 5. Privacy disclosures and usage display (`UI-PRV`)

- **UI-PRV-1 (Data boundary disclosure):** Before the first request to any cloud provider, whenever switching providers, and whenever enabling opt-in Cloud Vision-LLM mode, the UI must clearly state which service is active and whether recognized text only or cropped images will be transmitted.

- **UI-PRV-2 (Honest usage and credit reporting):** The UI must display usage matching provider capability: exact token or character counts, Phase 2 Gateway free quota / remaining credit balance, clearly labeled local estimates, or "usage unavailable".
