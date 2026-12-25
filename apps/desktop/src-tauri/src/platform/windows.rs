//! Windows 10/11 platform stubs.
//! Concrete WinRT/Win32 bindings (`Windows.Graphics.Capture`, `WDA_EXCLUDEFROMCAPTURE`,
//! `Windows.Media.Ocr`, Credential Manager) are implemented and verified in Phase 3.

use crate::core::errors::{OcrError, PlatformError};
use crate::core::types::{
    BoxFuture, CaptureFrame, LanguageCode, NormalizedRect, OcrBlock, SecretString,
};

use super::{
    CaptureBackend, CaptureSourceInfo, HotkeyAction, HotkeyManager, NativeOcrBackend,
    OverlayController, PlatformBundle, PlatformCapabilities, PlatformId, SecretStore,
};

struct WindowsCaptureBackend;

impl CaptureBackend for WindowsCaptureBackend {
    fn list_sources(&self) -> BoxFuture<'_, Result<Vec<CaptureSourceInfo>, PlatformError>> {
        Box::pin(async {
            Err(PlatformError::NotImplemented(
                "Windows.Graphics.Capture source enumeration",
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
                "Windows.Graphics.Capture single-frame capture",
            ))
        })
    }
}

struct WindowsOverlayController;

impl OverlayController for WindowsOverlayController {
    fn set_click_through(&self, _label: &str, _enabled: bool) -> Result<(), PlatformError> {
        Err(PlatformError::NotImplemented(
            "Win32 WS_EX_TRANSPARENT / WS_EX_LAYERED toggle",
        ))
    }

    fn set_exclude_from_capture(&self, _label: &str, _enabled: bool) -> Result<(), PlatformError> {
        Err(PlatformError::NotImplemented(
            "Win32 SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)",
        ))
    }

    fn set_visible(&self, _label: &str, _visible: bool) -> Result<(), PlatformError> {
        Err(PlatformError::NotImplemented("Win32 overlay visibility"))
    }
}

struct WindowsHotkeyManager;

impl HotkeyManager for WindowsHotkeyManager {
    fn register(&self, _action: HotkeyAction, _accelerator: &str) -> Result<(), PlatformError> {
        Err(PlatformError::NotImplemented("Win32 RegisterHotKey"))
    }

    fn unregister_all(&self) -> Result<(), PlatformError> {
        Ok(())
    }
}

struct WindowsNativeOcrBackend;

impl NativeOcrBackend for WindowsNativeOcrBackend {
    fn is_available(&self) -> bool {
        true
    }

    fn recognize(
        &self,
        _frame: &CaptureFrame,
        _language: &LanguageCode,
    ) -> BoxFuture<'_, Result<Vec<OcrBlock>, OcrError>> {
        Box::pin(async {
            Err(OcrError::Unavailable(
                "Windows.Media.Ocr adapter pending Phase 3",
            ))
        })
    }
}

struct WindowsSecretStore;

impl SecretStore for WindowsSecretStore {
    fn get_secret(
        &self,
        _service: &str,
        _key: &str,
    ) -> Result<Option<SecretString>, PlatformError> {
        Err(PlatformError::NotImplemented(
            "Windows Credential Manager read",
        ))
    }

    fn set_secret(
        &self,
        _service: &str,
        _key: &str,
        _secret: &SecretString,
    ) -> Result<(), PlatformError> {
        Err(PlatformError::NotImplemented(
            "Windows Credential Manager write",
        ))
    }

    fn delete_secret(&self, _service: &str, _key: &str) -> Result<(), PlatformError> {
        Err(PlatformError::NotImplemented(
            "Windows Credential Manager delete",
        ))
    }
}

/// Builds the Windows platform adapter bundle.
pub fn build_bundle() -> PlatformBundle {
    PlatformBundle {
        capabilities: PlatformCapabilities {
            platform: PlatformId::Windows,
            capture_supported: true,
            overlay_exclude_from_capture: true,
            native_ocr_available: true,
            global_hotkeys_supported: true,
            secure_keyring_available: true,
        },
        capture: Box::new(WindowsCaptureBackend),
        overlay: Box::new(WindowsOverlayController),
        hotkeys: Box::new(WindowsHotkeyManager),
        native_ocr: Box::new(WindowsNativeOcrBackend),
        secrets: Box::new(WindowsSecretStore),
    }
}
