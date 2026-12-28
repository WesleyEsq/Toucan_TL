# ToucanTL (Toucan Translation Lens)

Cross-platform desktop screen translator for Japanese, Korean, and Chinese games, manga, emulators, and scanned media.

ToucanTL uses local-first Optical Character Recognition (OCR) and modern translation engines to translate text directly on screen with zero game-specific hooks or complex setup. It pairs a Windows-first, Linux-compatible **Tauri v2** desktop shell (React Web UI + Rust OS overlay/hotkey/sidecar host) with a **Python engine CLI** (`apps/engine/`) handling capture, OCR, text/bubble detection, translation providers, and local glossaries. It works with user-supplied API keys (BYOK), local OpenAI-compatible LLMs, and an optional managed cloud translation gateway.

## Documentation

Start with the core design documents in `doc/`:

- [About and Product Vision](doc/1-About.md)
- [Engineering and Documentation Guidelines](doc/2-guidelines.md)
- [System Architecture](doc/3-Architecture.md)
- [Desktop Client, Capture, and Overlays](doc/4-Client-and-Overlays.md)
- [Managed Cloud API Gateway](doc/5-Cloud-Gateway.md)
- [Development Plan](doc/6-Development-plan.md)
- [Testing Strategy](doc/7-Testing-strategy.md)
- [Threat Model](doc/8-Threat-model.md)
- [UI Design Direction](doc/9-UI-Design-Direction.md)

Detailed functional and non-functional requirements live in [doc/requirements/0-Overview-and-Scope.md](doc/requirements/0-Overview-and-Scope.md).

## License

ToucanTL is licensed under the [Apache License 2.0](LICENSE) (`Apache-2.0`).
