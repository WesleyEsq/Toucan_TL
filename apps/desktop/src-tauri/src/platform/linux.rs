//! Linux Wayland platform stubs. Full portal/PipeWire capture lands in Phase 1.

use crate::core::errors::{OcrError, PlatformError};
use crate::core::types::{
    BoxFuture, CaptureFrame, LanguageCode, NormalizedRect, OcrBlock, SecretString,
};

use super::{
    CaptureBackend, CaptureSourceInfo, HotkeyAction, HotkeyManager, NativeOcrBackend,
    OverlayController, PlatformBundle, PlatformCapabilities, PlatformId, SecretStore,
};

struct LinuxCaptureBackend;

impl CaptureBackend for LinuxCaptureBackend {
    fn list_sources(&self) -> BoxFuture<'_, Result<Vec<CaptureSourceInfo>, PlatformError>> {
        Box::pin(async {
            Err(PlatformError::NotImplemented(
                "xdg-desktop-portal ScreenCast source listing",
            ))
        })
    }

    fn capture_once(
        &self,
        _source_id: &str,
        _region: NormalizedRect,
    ) -> BoxFuture<'_, Result<CaptureFrame, PlatformError>> {
        Box::pin(async {
            Err(PlatformError::NotImplemented(
                "xdg-desktop-portal + PipeWire frame capture",
            ))
        })
    }
}

struct LinuxOverlayController;

impl OverlayController for LinuxOverlayController {
    fn set_click_through(&self, _label: &str, _enabled: bool) -> Result<(), PlatformError> {
        Err(PlatformError::NotImplemented(
            "Wayland compositor click-through input region",
        ))
    }

    fn set_exclude_from_capture(&self, _label: &str, _enabled: bool) -> Result<(), PlatformError> {
        // Wayland provides no equivalent to WDA_EXCLUDEFROMCAPTURE.
        Err(PlatformError::Unsupported(
            "exclude-from-capture is unavailable on Wayland",
        ))
    }

    fn set_visible(&self, _label: &str, _visible: bool) -> Result<(), PlatformError> {
        Err(PlatformError::NotImplemented("Wayland overlay visibility"))
    }
}

struct LinuxHotkeyManager;

impl HotkeyManager for LinuxHotkeyManager {
    fn register(&self, _action: HotkeyAction, _accelerator: &str) -> Result<(), PlatformError> {
        Err(PlatformError::NotImplemented(
            "xdg-desktop-portal GlobalShortcuts registration",
        ))
    }

    fn unregister_all(&self) -> Result<(), PlatformError> {
        Ok(())
    }
}

struct LinuxNativeOcrBackend;

impl NativeOcrBackend for LinuxNativeOcrBackend {
    fn is_available(&self) -> bool {
        false
    }

    fn recognize(
        &self,
        _frame: &CaptureFrame,
        _language: &LanguageCode,
    ) -> BoxFuture<'_, Result<Vec<OcrBlock>, OcrError>> {
        Box::pin(async { Err(OcrError::Unavailable("Linux uses ONNX or Vision OCR")) })
    }
}

struct LinuxSecretStore;

impl SecretStore for LinuxSecretStore {
    fn get_secret(
        &self,
        _service: &str,
        _key: &str,
    ) -> Result<Option<SecretString>, PlatformError> {
        Err(PlatformError::NotImplemented("SecretService keyring read"))
    }

    fn set_secret(
        &self,
        _service: &str,
        _key: &str,
        _secret: &SecretString,
    ) -> Result<(), PlatformError> {
        Err(PlatformError::NotImplemented("SecretService keyring write"))
    }

    fn delete_secret(&self, _service: &str, _key: &str) -> Result<(), PlatformError> {
        Err(PlatformError::NotImplemented(
            "SecretService keyring delete",
        ))
    }
}

/// Builds the Linux Wayland platform adapter bundle.
pub fn build_bundle() -> PlatformBundle {
    PlatformBundle {
        capabilities: PlatformCapabilities {
            platform: PlatformId::Linux,
            capture_supported: true,
            overlay_exclude_from_capture: false,
            native_ocr_available: false,
            global_hotkeys_supported: false,
            secure_keyring_available: true,
        },
        capture: Box::new(LinuxCaptureBackend),
        overlay: Box::new(LinuxOverlayController),
        hotkeys: Box::new(LinuxHotkeyManager),
        native_ocr: Box::new(LinuxNativeOcrBackend),
        secrets: Box::new(LinuxSecretStore),
    }
}
