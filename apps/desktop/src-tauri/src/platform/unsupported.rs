//! Fallback platform bundle for unsupported compilation targets.

use crate::core::errors::{OcrError, PlatformError};
use crate::core::types::{
    BoxFuture, CaptureFrame, LanguageCode, NormalizedRect, OcrBlock, SecretString,
};

use super::{
    CaptureBackend, CaptureSourceInfo, HotkeyAction, HotkeyManager, NativeOcrBackend,
    OverlayController, PlatformBundle, PlatformCapabilities, PlatformId, SecretStore,
};

struct UnsupportedPlatform;

impl CaptureBackend for UnsupportedPlatform {
    fn list_sources(&self) -> BoxFuture<'_, Result<Vec<CaptureSourceInfo>, PlatformError>> {
        Box::pin(async { Err(PlatformError::Unsupported("capture")) })
    }

    fn capture_once(
        &self,
        _source_id: &str,
        _region: NormalizedRect,
    ) -> BoxFuture<'_, Result<CaptureFrame, PlatformError>> {
        Box::pin(async { Err(PlatformError::Unsupported("capture")) })
    }
}

impl OverlayController for UnsupportedPlatform {
    fn set_click_through(&self, _label: &str, _enabled: bool) -> Result<(), PlatformError> {
        Err(PlatformError::Unsupported("overlay"))
    }

    fn set_exclude_from_capture(&self, _label: &str, _enabled: bool) -> Result<(), PlatformError> {
        Err(PlatformError::Unsupported("overlay capture exclusion"))
    }

    fn set_visible(&self, _label: &str, _visible: bool) -> Result<(), PlatformError> {
        Err(PlatformError::Unsupported("overlay"))
    }
}

impl HotkeyManager for UnsupportedPlatform {
    fn register(&self, _action: HotkeyAction, _accelerator: &str) -> Result<(), PlatformError> {
        Err(PlatformError::Unsupported("global hotkeys"))
    }

    fn unregister_all(&self) -> Result<(), PlatformError> {
        Ok(())
    }
}

impl NativeOcrBackend for UnsupportedPlatform {
    fn is_available(&self) -> bool {
        false
    }

    fn recognize(
        &self,
        _frame: &CaptureFrame,
        _language: &LanguageCode,
    ) -> BoxFuture<'_, Result<Vec<OcrBlock>, OcrError>> {
        Box::pin(async { Err(OcrError::Unavailable("unsupported OS")) })
    }
}

impl SecretStore for UnsupportedPlatform {
    fn get_secret(
        &self,
        _service: &str,
        _key: &str,
    ) -> Result<Option<SecretString>, PlatformError> {
        Err(PlatformError::Unsupported("secret store"))
    }

    fn set_secret(
        &self,
        _service: &str,
        _key: &str,
        _secret: &SecretString,
    ) -> Result<(), PlatformError> {
        Err(PlatformError::Unsupported("secret store"))
    }

    fn delete_secret(&self, _service: &str, _key: &str) -> Result<(), PlatformError> {
        Err(PlatformError::Unsupported("secret store"))
    }
}

/// Builds a non-functional fallback bundle for unsupported OS targets.
pub fn build_bundle() -> PlatformBundle {
    PlatformBundle {
        capabilities: PlatformCapabilities {
            platform: PlatformId::Unsupported,
            capture_supported: false,
            overlay_exclude_from_capture: false,
            native_ocr_available: false,
            global_hotkeys_supported: false,
            secure_keyring_available: false,
        },
        capture: Box::new(UnsupportedPlatform),
        overlay: Box::new(UnsupportedPlatform),
        hotkeys: Box::new(UnsupportedPlatform),
        native_ocr: Box::new(UnsupportedPlatform),
        secrets: Box::new(UnsupportedPlatform),
    }
}
