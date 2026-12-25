//! Translation provider port and capability descriptors.

use serde::{Deserialize, Serialize};

use crate::core::errors::ProviderError;
use crate::core::types::{BoxFuture, LanguageCode, OcrBlock, SeqId, SessionId};

/// Kind of usage telemetry a translation provider can report.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum UsageUnit {
    Tokens,
    Characters,
    GatewayCredits,
    LocalEstimate,
    Unavailable,
}

/// Declarative capabilities advertised by a translation provider adapter.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ProviderCapabilities {
    pub id: String,
    pub supports_context: bool,
    pub supports_vision: bool,
    pub supports_streaming: bool,
    pub supports_cancellation: bool,
    pub usage_unit: UsageUnit,
}

/// Source-agnostic translation request dispatched by the session service.
#[derive(Debug, Clone)]
pub struct TranslationRequest {
    pub session_id: SessionId,
    pub seq_id: SeqId,
    pub source_lang: LanguageCode,
    pub target_lang: LanguageCode,
    pub blocks: Vec<OcrBlock>,
}

/// Usage metadata attached to a completed translation response.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct UsageReport {
    pub unit: UsageUnit,
    pub amount: Option<u64>,
    pub cache_hit: bool,
}

/// Normalized response returned by any translation provider.
#[derive(Debug, Clone)]
pub struct TranslationResult {
    pub session_id: SessionId,
    pub seq_id: SeqId,
    pub translated_blocks: Vec<String>,
    pub usage: UsageReport,
}

/// Unified port for BYOK clouds, local OpenAI-compatible servers, MT, Vision, and Gateway.
pub trait TranslationProvider: Send + Sync {
    fn capabilities(&self) -> &ProviderCapabilities;
    fn translate(
        &self,
        request: TranslationRequest,
    ) -> BoxFuture<'_, Result<TranslationResult, ProviderError>>;
}
