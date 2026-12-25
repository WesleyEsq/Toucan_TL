//! Core domain newtypes, state machine enums, and helper traits.

use std::fmt;
use std::future::Future;
use std::pin::Pin;
use std::time::{SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};

use super::errors::CoreError;

/// Dyn-compatible boxed async return type used across port traits.
pub type BoxFuture<'a, T> = Pin<Box<dyn Future<Output = T> + Send + 'a>>;

/// Unique identifier for a translation session.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord, Serialize, Deserialize)]
pub struct SessionId(pub u64);

/// Monotonically increasing sequence identifier inside a translation session.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord, Serialize, Deserialize)]
pub struct SeqId(pub u64);

/// Normalized BCP-47-like language identifier (e.g., "ja", "ko", "zh-Hans", "en").
#[derive(Debug, Clone, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct LanguageCode(String);

impl LanguageCode {
    /// Creates a validated language code.
    pub fn new(code: impl Into<String>) -> Result<Self, CoreError> {
        let trimmed = code.into().trim().to_string();
        if trimmed.is_empty() {
            return Err(CoreError::EmptyLanguageCode);
        }
        Ok(Self(trimmed))
    }

    /// Returns the inner code string.
    pub fn as_str(&self) -> &str {
        &self.0
    }
}

/// Wrapper for sensitive credentials that always redacts contents in Debug output.
/// Safe placeholder until `secrecy::SecretString` (with `zeroize` on drop) is added
/// alongside the keyring and HTTP provider adapters.
#[derive(Clone)]
pub struct SecretString(String);

impl SecretString {
    pub fn new(value: impl Into<String>) -> Self {
        Self(value.into())
    }

    /// Exposes the raw secret strictly at the boundary that sends or persists it.
    pub fn expose_secret(&self) -> &str {
        &self.0
    }
}

impl fmt::Debug for SecretString {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("SecretString([REDACTED])")
    }
}

/// Rectangle expressed in normalized [0.0, 1.0] coordinates relative to a frame.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct NormalizedRect {
    pub x: f32,
    pub y: f32,
    pub width: f32,
    pub height: f32,
}

impl NormalizedRect {
    /// Validates and constructs a normalized rectangle contained within [0.0, 1.0].
    pub fn new(x: f32, y: f32, width: f32, height: f32) -> Result<Self, CoreError> {
        let all_finite = x.is_finite() && y.is_finite() && width.is_finite() && height.is_finite();
        let in_bounds = x >= 0.0
            && y >= 0.0
            && width > 0.0
            && height > 0.0
            && x + width <= 1.0 + f32::EPSILON
            && y + height <= 1.0 + f32::EPSILON;

        if !all_finite || !in_bounds {
            return Err(CoreError::InvalidNormalizedRect);
        }

        Ok(Self {
            x,
            y,
            width,
            height,
        })
    }

    /// Returns a rectangle covering the entire frame.
    pub fn full_frame() -> Self {
        Self {
            x: 0.0,
            y: 0.0,
            width: 1.0,
            height: 1.0,
        }
    }
}

/// Raw pixel format for in-memory captured frames.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum PixelFormat {
    Bgra8,
    Rgba8,
}

/// In-memory captured frame paired with dimensions and monotonic timestamp.
#[derive(Debug, Clone)]
pub struct CaptureFrame {
    pub width: u32,
    pub height: u32,
    pub format: PixelFormat,
    pub timestamp_ms: u64,
    pub data: Vec<u8>,
}

/// Orientation of a detected OCR text block.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum TextOrientation {
    Horizontal,
    Vertical,
}

/// Single recognized text region returned by an OCR engine.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct OcrBlock {
    pub text: String,
    pub bbox: NormalizedRect,
    pub orientation: TextOrientation,
    pub confidence: Option<f32>,
}

/// Algebraic state machine for the active translation session.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum SessionState {
    Idle,
    WaitingPermission,
    Watching,
    Snipping,
    Translating { seq_id: u64 },
    Paused { reason: String },
    Error { code: String, message: String },
}

/// Clock port for deterministic testing of debounce windows and retries.
pub trait Clock: Send + Sync {
    fn now_ms(&self) -> u64;
}

/// Production clock backed by system time.
#[derive(Debug, Default)]
pub struct SystemClock;

impl Clock for SystemClock {
    fn now_ms(&self) -> u64 {
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| u64::try_from(d.as_millis()).unwrap_or(u64::MAX))
            .unwrap_or(0)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalized_rect_accepts_valid_bounds() {
        let rect = NormalizedRect::new(0.1, 0.2, 0.5, 0.3);
        assert!(rect.is_ok());
    }

    #[test]
    fn normalized_rect_rejects_out_of_bounds_or_zero_size() {
        assert_eq!(
            NormalizedRect::new(-0.1, 0.0, 0.5, 0.5),
            Err(CoreError::InvalidNormalizedRect)
        );
        assert_eq!(
            NormalizedRect::new(0.8, 0.0, 0.5, 0.5),
            Err(CoreError::InvalidNormalizedRect)
        );
        assert_eq!(
            NormalizedRect::new(0.0, 0.0, 0.0, 0.5),
            Err(CoreError::InvalidNormalizedRect)
        );
        assert_eq!(
            NormalizedRect::new(f32::NAN, 0.0, 0.5, 0.5),
            Err(CoreError::InvalidNormalizedRect)
        );
    }

    #[test]
    fn language_code_rejects_blank_input() {
        assert_eq!(LanguageCode::new("   "), Err(CoreError::EmptyLanguageCode));
        assert_eq!(LanguageCode::new("ja").unwrap().as_str(), "ja");
    }

    #[test]
    fn secret_string_redacts_debug_output() {
        let secret = SecretString::new("sk-top-secret");
        assert_eq!(format!("{secret:?}"), "SecretString([REDACTED])");
        assert_eq!(secret.expose_secret(), "sk-top-secret");
    }
}
