//! Typed error enums across core and adapter boundaries.

use thiserror::Error;

/// Errors originating from domain validation or pipeline state transitions.
#[derive(Debug, Error, Clone, PartialEq, Eq)]
pub enum CoreError {
    #[error("normalized rectangle coordinates must be finite and within [0.0, 1.0]")]
    InvalidNormalizedRect,
    #[error("language code cannot be empty")]
    EmptyLanguageCode,
}

/// Errors produced by OS capture, overlay, hotkey, or keyring adapters.
#[derive(Debug, Error, Clone, PartialEq, Eq)]
pub enum PlatformError {
    #[error("feature is not supported on this platform: {0}")]
    Unsupported(&'static str),
    #[error("platform implementation pending: {0}")]
    NotImplemented(&'static str),
    #[error("capture permission denied by user")]
    PermissionDenied,
    #[error("capture stream interrupted: {0}")]
    StreamInterrupted(String),
    #[error("secret store error: {0}")]
    SecretStore(String),
}

/// Errors produced by OCR engines.
#[derive(Debug, Error, Clone, PartialEq, Eq)]
pub enum OcrError {
    #[error("OCR backend is not available: {0}")]
    Unavailable(&'static str),
    #[error("OCR inference failed: {0}")]
    InferenceFailed(String),
}

/// Errors produced by translation provider adapters.
#[derive(Debug, Error, Clone, PartialEq, Eq)]
pub enum ProviderError {
    #[error("provider request timed out")]
    Timeout,
    #[error("provider rate limit exceeded")]
    RateLimited,
    #[error("provider request cancelled")]
    Cancelled,
    #[error("provider returned malformed output: {0}")]
    MalformedResponse(String),
    #[error("provider is offline or unreachable: {0}")]
    Offline(String),
    #[error("insufficient credits on managed gateway")]
    InsufficientCredits,
}
