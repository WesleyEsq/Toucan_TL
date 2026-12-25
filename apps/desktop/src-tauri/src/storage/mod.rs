//! Local persistence ports for glossaries, profiles, and settings.

use serde::{Deserialize, Serialize};
use thiserror::Error;

/// Errors originating from local persistence repositories.
#[derive(Debug, Error, Clone, PartialEq, Eq)]
pub enum StorageError {
    #[error("storage backend error: {0}")]
    Backend(String),
}

/// User-confirmed glossary entry scoped to a game or reading profile.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct GlossaryEntry {
    pub id: String,
    pub profile_id: String,
    pub source_term: String,
    pub target_term: String,
    pub note: Option<String>,
}

/// Repository port for durable user-confirmed character names and terminology.
pub trait GlossaryRepository: Send + Sync {
    fn list_by_profile(&self, profile_id: &str) -> Result<Vec<GlossaryEntry>, StorageError>;
    fn upsert(&self, entry: GlossaryEntry) -> Result<(), StorageError>;
    fn delete(&self, id: &str) -> Result<(), StorageError>;
}
