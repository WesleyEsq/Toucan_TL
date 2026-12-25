//! OCR engine port and capability descriptors.

use serde::{Deserialize, Serialize};

use crate::core::errors::OcrError;
use crate::core::types::{BoxFuture, CaptureFrame, LanguageCode, OcrBlock};

/// Declarative capabilities advertised by an OCR backend.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct OcrCapabilities {
    pub id: String,
    pub supported_languages: Vec<LanguageCode>,
    pub supports_vertical_text: bool,
    pub returns_bounding_boxes: bool,
}

/// Unified port for local OCR engines (Windows native OCR, ONNX CJK/manga models).
pub trait OcrEngine: Send + Sync {
    fn capabilities(&self) -> &OcrCapabilities;
    fn recognize(
        &self,
        frame: &CaptureFrame,
        language: &LanguageCode,
    ) -> BoxFuture<'_, Result<Vec<OcrBlock>, OcrError>>;
}
