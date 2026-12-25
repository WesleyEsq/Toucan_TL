//! OS abstraction layer. All `#[cfg(target_os = ...)]` branching stays inside this module.

use serde::{Deserialize, Serialize};

use crate::core::errors::{OcrError, PlatformError};
use crate::core::types::{
    BoxFuture, CaptureFrame, LanguageCode, NormalizedRect, OcrBlock, SecretString,
};

#[cfg(target_os = "linux")]
mod linux;
#[cfg(not(any(target_os = "windows", target_os = "linux")))]
mod unsupported;
#[cfg(target_os = "windows")]
mod windows;

/// Identifies the host operating system family.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PlatformId {
    Windows,
    Linux,
    Unsupported,
}

/// Capabilities reported by the active platform bundle.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct PlatformCapabilities {
    pub platform: PlatformId,
    pub capture_supported: bool,
    pub overlay_exclude_from_capture: bool,
    pub native_ocr_available: bool,
    pub global_hotkeys_supported: bool,
    pub secure_keyring_available: bool,
}

/// Metadata describing an available monitor or window capture source.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct CaptureSourceInfo {
    pub id: String,
    pub label: String,
    pub is_window: bool,
}

/// Action identifier bound to a global hotkey.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum HotkeyAction {
    SnipAndTranslate,
    FullScreenTranslate,
    ToggleWatchPause,
    ToggleClickThrough,
}

/// Screen and window capture port (`Windows.Graphics.Capture` / `xdg-desktop-portal`).
pub trait CaptureBackend: Send + Sync {
    fn list_sources(&self) -> BoxFuture<'_, Result<Vec<CaptureSourceInfo>, PlatformError>>;
    fn capture_once(
        &self,
        source_id: &str,
        region: NormalizedRect,
    ) -> BoxFuture<'_, Result<CaptureFrame, PlatformError>>;
}

/// Native overlay window control port (click-through, topmost, capture exclusion).
pub trait OverlayController: Send + Sync {
    fn set_click_through(&self, label: &str, enabled: bool) -> Result<(), PlatformError>;
    fn set_exclude_from_capture(&self, label: &str, enabled: bool) -> Result<(), PlatformError>;
    fn set_visible(&self, label: &str, visible: bool) -> Result<(), PlatformError>;
}

/// Global hotkey registration port.
pub trait HotkeyManager: Send + Sync {
    fn register(&self, action: HotkeyAction, accelerator: &str) -> Result<(), PlatformError>;
    fn unregister_all(&self) -> Result<(), PlatformError>;
}

/// Optional OS-provided OCR engine (`Windows.Media.Ocr` on Windows; unavailable on Linux).
pub trait NativeOcrBackend: Send + Sync {
    fn is_available(&self) -> bool;
    fn recognize(
        &self,
        frame: &CaptureFrame,
        language: &LanguageCode,
    ) -> BoxFuture<'_, Result<Vec<OcrBlock>, OcrError>>;
}

/// OS-backed credential storage port (Windows Credential Manager / Linux SecretService).
pub trait SecretStore: Send + Sync {
    fn get_secret(&self, service: &str, key: &str) -> Result<Option<SecretString>, PlatformError>;
    fn set_secret(
        &self,
        service: &str,
        key: &str,
        secret: &SecretString,
    ) -> Result<(), PlatformError>;
    fn delete_secret(&self, service: &str, key: &str) -> Result<(), PlatformError>;
}

/// Composition bundle holding the active platform's concrete adapters.
pub struct PlatformBundle {
    pub capabilities: PlatformCapabilities,
    pub capture: Box<dyn CaptureBackend>,
    pub overlay: Box<dyn OverlayController>,
    pub hotkeys: Box<dyn HotkeyManager>,
    pub native_ocr: Box<dyn NativeOcrBackend>,
    pub secrets: Box<dyn SecretStore>,
}

/// Constructs the platform adapter bundle for the current compile target.
pub fn create_platform_bundle() -> PlatformBundle {
    #[cfg(target_os = "windows")]
    {
        windows::build_bundle()
    }
    #[cfg(target_os = "linux")]
    {
        linux::build_bundle()
    }
    #[cfg(not(any(target_os = "windows", target_os = "linux")))]
    {
        unsupported::build_bundle()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn create_platform_bundle_matches_compile_target() {
        let bundle = create_platform_bundle();
        #[cfg(target_os = "linux")]
        {
            assert_eq!(bundle.capabilities.platform, PlatformId::Linux);
            assert!(!bundle.native_ocr.is_available());
            assert!(!bundle.capabilities.overlay_exclude_from_capture);
        }
        #[cfg(target_os = "windows")]
        {
            assert_eq!(bundle.capabilities.platform, PlatformId::Windows);
            assert!(bundle.capabilities.overlay_exclude_from_capture);
        }
        #[cfg(not(any(target_os = "windows", target_os = "linux")))]
        {
            assert_eq!(bundle.capabilities.platform, PlatformId::Unsupported);
            assert!(!bundle.capabilities.capture_supported);
        }
    }
}
