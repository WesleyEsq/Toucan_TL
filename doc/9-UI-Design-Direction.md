# UI design direction

Status: active design baseline. This document locks in the visual language, interaction model, and surface-by-surface feel for the ToucanTL desktop client. Functional UI requirements live in [3-Functional-UI-and-Workspaces.md](requirements/3-Functional-UI-and-Workspaces.md), platform overlay mechanics live in [4-Client-and-Overlays.md](4-Client-and-Overlays.md), and accessibility and contrast constraints (`NFR-ACC-*`) live in [4-Non-Functional-Requirements.md](requirements/4-Non-Functional-Requirements.md).

---

## 1. Core principle: a tool that disappears

A screen translator shares display space directly with the game, manga, or media the user is trying to enjoy. Generic desktop utility chrome competes with that content and breaks immersion.

ToucanTL separates two distinct states across its interface:

- **Playing mode:** Overlays show only translated text (and optional source text) with minimal, high-contrast framing. Window chrome, buttons, and configuration controls stay out of sight.
- **Configuring mode:** Controls appear cleanly when unlocked, summoned, or opened in the main window, keeping common session actions fast and predictable.

Readability, restraint, typography, and spacing define the product's look—not decorative effects, blur, gradients, or loud branding. This aligns directly with the flat, solid, high-contrast styling required by `NFR-ACC-4` and [2-guidelines.md](2-guidelines.md).

---

## 2. Reference patterns (borrow vs. avoid)

Rather than inventing unfamiliar overlay conventions, ToucanTL draws from tools PC gamers already use every day:

- **Discord overlay and desktop client:**
  - Borrow: the two-state overlay model (locked click-through ghost mode vs. unlocked edit mode where chrome appears only while adjusting), calm matte-dark neutral surfaces, a clear left-side navigation rail, and one unmistakable active status indicator.
  - Avoid: social chrome, loud brand saturation, busy badges, and decorative motion.

- **Steam Overlay and Quick Access menu:**
  - Borrow: minimal in-game controls focused on the few actions players actually reach for mid-session (Watch/Pause, Snip, Lock/Unlock, Mode/Opacity), with generous click and focus targets that scale naturally to 200% zoom and keyboard navigation.
  - Avoid: full-screen takeover menus that pull focus away from the game unnecessarily.

- **Xbox Game Bar and OBS Studio:**
  - Borrow: pinned adjustable widgets with straightforward opacity and lock controls (for the Subtitle Lens), paired with a clean split between source inspection and live output (Side Panel vs. overlay).
  - Avoid: dense multi-pane technical dock grids and constant telemetry meters.

- **mpv and modern game subtitles:**
  - Borrow: legibility-first subtitle styling—opaque or adjustable flat backdrop pills, optional crisp text outline or shadow for low-opacity setups, capped line width so eyes do not scan edge-to-edge on ultrawide monitors, and balanced CJK/Latin font pairing.
  - Avoid: bare semi-transparent text floating over bright scenes or cramped tiny fonts.

- **Legacy desktop screen translators:**
  - Borrow: direct access to raw OCR text alongside translated output so users can distinguish recognition mistakes from translation errors, copy text, or save terms.
  - Avoid: crowded single-window checkbox walls and unlabeled mystery icons.

---

## 3. Direction by UI surface

Each window serves a different moment in the user's workflow and should be styled for that role rather than reusing one generic card layout. Following prototype validation, ToucanTL prioritizes the surfaces in this order:

### In-Place Bounding-Box Overlay (primary)

The hero display mode across manga pages, RPG menus, HUDs, and game dialogue:

- Remains completely invisible until a snip or active translation renders.
- Draws each translated block over its source rectangle with a 100% solid flat default backdrop estimated via quantized interior-mode color sampling (avoiding dark speech-bubble borders and wooden frames), paired with collision-clamped horizontal reflow so narrow vertical manga strips never overlap adjacent bubbles or faces.
- Keeps dismissal lightweight and unobtrusive (matching the `Escape` safety requirement in `UI-OVR-3`).
- On Windows, supports both On-Demand Snip and Continuous Watch cleanly via `WDA_EXCLUDEFROMCAPTURE`. On Linux Wayland, On-Demand Snip hides the overlay before capturing; Continuous Watch requires extra care (single-window capture, hide/rescan, or echo suppression) due to compositor limits documented in [4-Client-and-Overlays.md](4-Client-and-Overlays.md).

### Floating Subtitle Lens (secondary / optional)

Kept as a lightweight opt-in mode (primarily for users who prefer fixed-position dialogue subtitles):

- **Locked state:** Displays translated text (plus optional source line) inside a flat, adjustable backdrop pill or crisp outlined text block. No title bar, no buttons, no persistent borders or window chrome.
- **Unlocked state:** Reveals subtle corner resize handles and a compact floating toolbar limited to immediate controls (Lock, Source toggle, Opacity, Switch to Side Panel).

### Docked / Side Panel (situational / utility)

Used on second monitors, streaming setups, raw OCR inspection, copy/glossary actions, and as the universal Linux Wayland fallback:

- Feels like a calm, readable transcript feed (closer to a clean chat log than a raw debug console).
- Stacks muted source OCR text above crisp high-contrast translation text for quick visual scanning.
- Exposes lightweight row actions on hover or keyboard focus for copying text and adding entries to a glossary.

### Main Control Window

Used before and between sessions:

- Follows a compact Discord/Steam-style shell with a left navigation rail covering core areas: Live, Capture, Providers, Glossary, and Settings.
- Anchors a single persistent status strip showing the active session state, data boundary (`Local Only`, `Cloud Text`, or `Cloud Vision`), and active provider/usage summary—reinforcing `UI-PRV-1` and `UI-PRV-2` without nagging popups.
- First-run onboarding and region selection inherit the same calm surfaces, spacing, and generous focus targets.

---

## 4. Visual tokens and guardrails

The canonical CSS custom properties live in [styles.css](../apps/desktop/src/styles.css):

- **Flat theme presets:**
  - *Dark Neutral* (default): matte charcoal surfaces (`#1e1f22` background, `#26282c` surface, `#2f3136` raised, `#191a1d` rail, `#3a3d45` border, `#f0f1f3` text, `#a6abb5` muted).
  - *Light Paper*: neutral light surfaces (`#f3f2ef` background, `#faf9f6` surface, `#ffffff` raised, `#e7e5df` rail, `#cfcbc2` border, `#1c1b18` text, `#5a564e` muted) suited to bright manga pages and document workflows.
  - *High Contrast*: pure black background and surfaces with white borders and text for busy HUDs and accessibility needs.
- **Locked Amber accent:** Reserve warm amber (`#e0a13a` in Dark Neutral, `#b36b00` in Light Paper, `#ffbf2e` in High Contrast) strictly for active states (such as `Watching`), keyboard focus rings, and primary actions. Avoid multi-color status noise.
- **Semantic status colors:** Green for local-only/healthy states (`#4ead77` dark, `#1f7a49` light, `#5cff9d` high contrast) and muted red for errors or vision-mode caution (`#e06c65` dark, `#b5342e` light, `#ff756b` high contrast).
- **Typography first:** Use a clean sans-serif UI typeface with clear size/weight hierarchy. Overlay and subtitle text allow user-configurable size, line height, and backdrop opacity, with a crisp outline/shadow option when backdrop opacity is lowered.
- **Line measure:** Cap wrapped subtitle/bubble text width so long translated lines stay readable instead of stretching across wide displays.
- **Zero decorative motion:** Prefer instant show/hide and crisp state switches. Avoid bouncing spinners, pulsing glows, or animated backgrounds over live footage.

---

## 5. Explicit anti-patterns

- No glassmorphism, backdrop blur, or heavy drop-shadow styling over live games (hurts legibility, WebView performance, and `NFR-ACC-4`).
- No neon "gamer RGB" gradients or decorative borders.
- No permanent toolbars, title bars, or resize chrome on locked overlays.
- No single crowded configuration screen packed with unlabeled toggles or cryptic icons.
- No bare low-contrast text layered directly onto uncontrolled background imagery.

---

## 6. Design validation status

An initial interactive HTML prototype validated all four surfaces across Dark Neutral, Light Paper, and High Contrast themes over mock VN, RPG, and B&W manga scenes. That review established the In-Place Bounding-Box Overlay as the primary mode, locked the restrained Amber accent, and produced the CSS tokens stored in [styles.css](../apps/desktop/src/styles.css). Future views (first-run wizard, capture setup, provider forms, glossary editor) should reuse these tokens directly.
