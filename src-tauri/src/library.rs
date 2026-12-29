//! M5-T02 Design Library backend: versioned JSON save/load, schema migration,
//! canonical content hashing, dirty-state tracking, and pre-run disk-space checks.
//!
//! User designs live under the v2 app-data library directory. Example designs
//! are read-only reference files and are never writable. Hidden verification
//! fixtures are never listed.

use serde::{Deserialize, Serialize};
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::Arc;

/// Current design-file schema version written by this backend.
/// Matches the shipped `docs/schemas/design.schema.json` record convention (`1.0.0`).
pub const CURRENT_DESIGN_SCHEMA_VERSION: &str = "1.0.0";

/// Older design schema versions that this backend can preview and migrate.
/// `0.1.0` is the pre-1.0.0 identifier used by early structural design fixtures.
pub const SUPPORTED_OLDER_SCHEMA_VERSIONS: &[&str] = &["0.1.0"];

pub const DESIGN_FILE_SUFFIX: &str = ".json";
pub const USER_DESIGNS_SUBDIR: &str = "user";
pub const BACKUP_SUBDIR: &str = "backups";
pub const EXAMPLE_KIND: &str = "example";
pub const USER_KIND: &str = "user";

const REQUIRED_DESIGN_FIELDS: &[&str] = &[
    "schema_version",
    "design_id",
    "name",
    "units",
    "archetype",
    "hierarchy",
    "materials",
    "thermal_hydraulics",
    "power_conversion",
    "content_hash",
];

const HDF5_EXTENSIONS: &[&str] = &["h5", "hdf5"];

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DesignKind {
    User,
    Example,
}

impl DesignKind {
    pub fn as_str(self) -> &'static str {
        match self {
            DesignKind::User => USER_KIND,
            DesignKind::Example => EXAMPLE_KIND,
        }
    }

    pub fn parse(raw: &str) -> Result<Self, LibraryError> {
        match raw {
            USER_KIND => Ok(DesignKind::User),
            EXAMPLE_KIND => Ok(DesignKind::Example),
            other => Err(LibraryError::InvalidRequest(format!(
                "design kind must be 'user' or 'example', got {}",
                other
            ))),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct LibraryErrorBody {
    pub error: String,
    pub error_code: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub design_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub kind: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub schema_version: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub details: Option<Value>,
}

#[derive(Debug, Clone)]
pub enum LibraryError {
    InvalidRequest(String),
    InvalidDesignId(String),
    PathTraversal(String),
    NotFound {
        kind: DesignKind,
        design_id: String,
    },
    ReadOnlyExample {
        design_id: String,
    },
    UnsupportedNewerSchema {
        design_id: String,
        schema_version: String,
    },
    MigrationRequired {
        design_id: String,
        preview: MigrationPreview,
    },
    MigrationNotConfirmed,
    SchemaInvalid(String),
    Io(String),
    DiskSpaceUnavailable(String),
    V1PathRejected(String),
}

impl LibraryError {
    pub fn error_code(&self) -> &'static str {
        match self {
            LibraryError::InvalidRequest(_) => "invalid_request",
            LibraryError::InvalidDesignId(_) => "invalid_design_id",
            LibraryError::PathTraversal(_) => "path_traversal",
            LibraryError::NotFound { .. } => "design_not_found",
            LibraryError::ReadOnlyExample { .. } => "example_design_read_only",
            LibraryError::UnsupportedNewerSchema { .. } => "unsupported_newer_schema_version",
            LibraryError::MigrationRequired { .. } => "migration_required",
            LibraryError::MigrationNotConfirmed => "migration_not_confirmed",
            LibraryError::SchemaInvalid(_) => "schema_invalid",
            LibraryError::Io(_) => "io_failure",
            LibraryError::DiskSpaceUnavailable(_) => "disk_space_unavailable",
            LibraryError::V1PathRejected(_) => "v1_path_rejected",
        }
    }

    pub fn http_status(&self) -> u16 {
        match self {
            LibraryError::InvalidRequest(_)
            | LibraryError::InvalidDesignId(_)
            | LibraryError::PathTraversal(_)
            | LibraryError::SchemaInvalid(_)
            | LibraryError::MigrationNotConfirmed
            | LibraryError::V1PathRejected(_) => 400,
            LibraryError::NotFound { .. } => 404,
            LibraryError::ReadOnlyExample { .. } => 403,
            LibraryError::UnsupportedNewerSchema { .. }
            | LibraryError::MigrationRequired { .. } => 409,
            LibraryError::Io(_) | LibraryError::DiskSpaceUnavailable(_) => 500,
        }
    }

    pub fn to_body(&self) -> LibraryErrorBody {
        let mut body = LibraryErrorBody {
            error: self.message(),
            error_code: self.error_code().to_string(),
            design_id: None,
            kind: None,
            schema_version: None,
            details: None,
        };
        match self {
            LibraryError::NotFound { kind, design_id } => {
                body.design_id = Some(design_id.clone());
                body.kind = Some(kind.as_str().to_string());
            }
            LibraryError::ReadOnlyExample { design_id } => {
                body.design_id = Some(design_id.clone());
                body.kind = Some(EXAMPLE_KIND.to_string());
            }
            LibraryError::UnsupportedNewerSchema {
                design_id,
                schema_version,
            } => {
                body.design_id = Some(design_id.clone());
                body.schema_version = Some(schema_version.clone());
                body.details = Some(json!({
                    "read_only": true,
                    "run_blocked": true,
                    "current_schema_version": CURRENT_DESIGN_SCHEMA_VERSION,
                }));
            }
            LibraryError::MigrationRequired { design_id, preview } => {
                body.design_id = Some(design_id.clone());
                body.schema_version = Some(preview.from_version.clone());
                body.details = serde_json::to_value(preview).ok();
            }
            _ => {}
        }
        body
    }

    pub fn message(&self) -> String {
        match self {
            LibraryError::InvalidRequest(msg)
            | LibraryError::InvalidDesignId(msg)
            | LibraryError::PathTraversal(msg)
            | LibraryError::SchemaInvalid(msg)
            | LibraryError::Io(msg)
            | LibraryError::DiskSpaceUnavailable(msg)
            | LibraryError::V1PathRejected(msg) => msg.clone(),
            LibraryError::NotFound { kind, design_id } => {
                format!("{} design not found: {}", kind.as_str(), design_id)
            }
            LibraryError::ReadOnlyExample { design_id } => format!(
                "example design {} is read-only and cannot be overwritten or deleted",
                design_id
            ),
            LibraryError::UnsupportedNewerSchema {
                design_id,
                schema_version,
            } => format!(
                "design {} uses unsupported newer schema_version {}; file is preserved read-only and blocked from running",
                design_id, schema_version
            ),
            LibraryError::MigrationRequired { design_id, preview } => format!(
                "design {} uses older schema_version {}; migration to {} requires confirmation",
                design_id, preview.from_version, preview.to_version
            ),
            LibraryError::MigrationNotConfirmed => {
                "migration requires confirm_migrate after reviewing the preview".to_string()
            }
        }
    }

    pub fn to_ipc_string(&self) -> String {
        serde_json::to_string(&self.to_body()).unwrap_or_else(|_| self.message())
    }
}

impl std::fmt::Display for LibraryError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}", self.message())
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SchemaVersion {
    pub major: u64,
    pub minor: u64,
    pub patch: u64,
}

impl SchemaVersion {
    pub fn parse(raw: &str) -> Result<Self, LibraryError> {
        let parts: Vec<&str> = raw.split('.').collect();
        if parts.len() != 3 {
            return Err(LibraryError::SchemaInvalid(format!(
                "schema_version must match X.Y.Z, got {}",
                raw
            )));
        }
        let parse_part = |p: &str| {
            p.parse::<u64>().map_err(|_| {
                LibraryError::SchemaInvalid(format!("schema_version must match X.Y.Z, got {}", raw))
            })
        };
        Ok(Self {
            major: parse_part(parts[0])?,
            minor: parse_part(parts[1])?,
            patch: parse_part(parts[2])?,
        })
    }

    pub fn as_tuple(&self) -> (u64, u64, u64) {
        (self.major, self.minor, self.patch)
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SchemaStatus {
    Current,
    OlderSupported,
    UnsupportedNewer,
    UnsupportedOther,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MigrationChange {
    pub field: String,
    pub action: String,
    pub detail: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MigrationPreview {
    pub requires_confirmation: bool,
    pub from_version: String,
    pub to_version: String,
    pub changes: Vec<MigrationChange>,
    pub file_mutated: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DesignSummary {
    pub design_id: String,
    pub name: String,
    pub kind: String,
    pub schema_version: String,
    pub schema_status: SchemaStatus,
    pub read_only: bool,
    pub usable_as_starter_template: bool,
    pub content_hash: Option<String>,
    pub run_blocked: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DesignRecord {
    pub design_id: String,
    pub kind: String,
    pub path: String,
    pub schema_version: String,
    pub schema_status: SchemaStatus,
    pub read_only: bool,
    pub usable_as_starter_template: bool,
    pub run_blocked: bool,
    pub content_hash: Option<String>,
    pub design: Value,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub migration: Option<MigrationPreview>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error_code: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HashResponse {
    pub content_hash: String,
    pub algorithm: String,
    pub canonicalization: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DirtyResponse {
    pub dirty: bool,
    pub current_hash: String,
    pub saved_hash: Option<String>,
    pub design_id: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DiskSpaceSnapshot {
    pub path: String,
    pub free_bytes: u64,
    pub total_bytes: u64,
    pub provider: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CleanupSuggestion {
    pub action: String,
    pub detail: String,
    pub reclaimable_bytes: u64,
    pub paths: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DiskSpaceCheckRequest {
    #[serde(default)]
    pub preset: Option<String>,
    #[serde(default)]
    pub required_bytes: Option<u64>,
    #[serde(default)]
    pub warning_bytes: Option<u64>,
    #[serde(default)]
    pub path: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DiskSpaceCheckResult {
    pub path: String,
    pub free_bytes: u64,
    pub total_bytes: u64,
    pub required_bytes: u64,
    pub warning_bytes: u64,
    pub preset: Option<String>,
    pub estimate: bool,
    pub estimate_basis: String,
    pub blocked: bool,
    pub low_space_warning: bool,
    pub cleanup_suggestions: Vec<CleanupSuggestion>,
    pub hdf5_file_count: u64,
    pub hdf5_bytes: u64,
}

pub trait DiskSpaceProvider: Send + Sync {
    fn snapshot(&self, path: &Path) -> Result<DiskSpaceSnapshot, LibraryError>;
}

#[derive(Debug, Default)]
pub struct SystemDiskSpaceProvider;

impl DiskSpaceProvider for SystemDiskSpaceProvider {
    fn snapshot(&self, path: &Path) -> Result<DiskSpaceSnapshot, LibraryError> {
        system_disk_space(path)
    }
}

#[derive(Debug, Clone)]
pub struct FixedDiskSpaceProvider {
    pub free_bytes: u64,
    pub total_bytes: u64,
}

impl DiskSpaceProvider for FixedDiskSpaceProvider {
    fn snapshot(&self, path: &Path) -> Result<DiskSpaceSnapshot, LibraryError> {
        Ok(DiskSpaceSnapshot {
            path: path.to_string_lossy().to_string(),
            free_bytes: self.free_bytes,
            total_bytes: self.total_bytes.max(self.free_bytes),
            provider: "fixed_test_provider".to_string(),
        })
    }
}

#[derive(Clone)]
pub struct DesignLibrary {
    pub library_root: PathBuf,
    pub example_root: PathBuf,
    pub jobs_root: PathBuf,
    disk: Arc<dyn DiskSpaceProvider>,
}

impl DesignLibrary {
    pub fn new(library_root: PathBuf, example_root: PathBuf, jobs_root: PathBuf) -> Self {
        Self {
            library_root,
            example_root,
            jobs_root,
            disk: Arc::new(SystemDiskSpaceProvider),
        }
    }

    pub fn with_disk_provider(mut self, disk: Arc<dyn DiskSpaceProvider>) -> Self {
        self.disk = disk;
        self
    }

    pub fn set_disk_provider(&mut self, disk: Arc<dyn DiskSpaceProvider>) {
        self.disk = disk;
    }

    pub fn user_dir(&self) -> PathBuf {
        self.library_root.join(USER_DESIGNS_SUBDIR)
    }

    pub fn backup_dir(&self) -> PathBuf {
        self.library_root.join(BACKUP_SUBDIR)
    }

    pub fn ensure_user_layout(&self) -> Result<(), LibraryError> {
        reject_v1_path(&self.library_root)?;
        fs::create_dir_all(self.user_dir()).map_err(|e| {
            LibraryError::Io(format!(
                "failed to create user design library {}: {}",
                self.user_dir().display(),
                e
            ))
        })?;
        fs::create_dir_all(self.backup_dir()).map_err(|e| {
            LibraryError::Io(format!(
                "failed to create design backup directory {}: {}",
                self.backup_dir().display(),
                e
            ))
        })?;
        Ok(())
    }

    pub fn list_designs(&self, kind: DesignKind) -> Result<Vec<DesignSummary>, LibraryError> {
        let dir = self.dir_for(kind)?;
        if !dir.is_dir() {
            return Ok(Vec::new());
        }
        let mut out = Vec::new();
        let entries = fs::read_dir(&dir)
            .map_err(|e| LibraryError::Io(format!("failed to list {}: {}", dir.display(), e)))?;
        for entry in entries {
            let entry =
                entry.map_err(|e| LibraryError::Io(format!("failed to read dir entry: {}", e)))?;
            let path = entry.path();
            if !path.is_file() {
                continue;
            }
            let Some(name) = path.file_name().and_then(|n| n.to_str()) else {
                continue;
            };
            if !name.ends_with(DESIGN_FILE_SUFFIX) || name.starts_with('.') {
                continue;
            }
            let design_id = name.trim_end_matches(DESIGN_FILE_SUFFIX);
            if validate_design_id(design_id).is_err() {
                continue;
            }
            match self.read_record(kind, design_id) {
                Ok(record) => out.push(DesignSummary {
                    design_id: record.design_id,
                    name: record
                        .design
                        .get("name")
                        .and_then(|v| v.as_str())
                        .unwrap_or(design_id)
                        .to_string(),
                    kind: record.kind,
                    schema_version: record.schema_version,
                    schema_status: record.schema_status,
                    read_only: record.read_only,
                    usable_as_starter_template: false,
                    content_hash: record.content_hash,
                    run_blocked: record.run_blocked,
                }),
                Err(_) => continue,
            }
        }
        out.sort_by(|a, b| a.design_id.cmp(&b.design_id));
        Ok(out)
    }

    pub fn get_design(
        &self,
        kind: DesignKind,
        design_id: &str,
    ) -> Result<DesignRecord, LibraryError> {
        self.read_record(kind, design_id)
    }

    pub fn save_design(
        &self,
        design_id: &str,
        mut design: Value,
    ) -> Result<DesignRecord, LibraryError> {
        validate_design_id(design_id)?;
        self.ensure_user_layout()?;
        reject_nulls(&design)?;
        let schema_version = schema_version_of(&design)?;
        match classify_schema_version(&schema_version)? {
            SchemaStatus::UnsupportedNewer => {
                return Err(LibraryError::UnsupportedNewerSchema {
                    design_id: design_id.to_string(),
                    schema_version,
                });
            }
            SchemaStatus::OlderSupported => {
                return Err(LibraryError::MigrationRequired {
                    design_id: design_id.to_string(),
                    preview: migration_preview(&design, &schema_version)?,
                });
            }
            SchemaStatus::UnsupportedOther => {
                return Err(LibraryError::SchemaInvalid(format!(
                    "unsupported schema_version {}",
                    schema_version
                )));
            }
            SchemaStatus::Current => {}
        }
        if let Some(obj) = design.as_object_mut() {
            obj.insert(
                "design_id".to_string(),
                Value::String(design_id.to_string()),
            );
            obj.insert(
                "schema_version".to_string(),
                Value::String(CURRENT_DESIGN_SCHEMA_VERSION.to_string()),
            );
        }
        validate_current_design(&design, design_id)?;
        let hash = compute_design_hash(&design)?;
        if let Some(obj) = design.as_object_mut() {
            obj.insert("content_hash".to_string(), Value::String(hash.clone()));
        }
        let path = self.user_file(design_id)?;
        atomic_write_json(&path, &design)?;
        self.read_record(DesignKind::User, design_id)
    }

    pub fn delete_design(&self, kind: DesignKind, design_id: &str) -> Result<Value, LibraryError> {
        if kind == DesignKind::Example {
            validate_design_id(design_id)?;
            return Err(LibraryError::ReadOnlyExample {
                design_id: design_id.to_string(),
            });
        }
        validate_design_id(design_id)?;
        let path = self.user_file(design_id)?;
        if !path.is_file() {
            return Err(LibraryError::NotFound {
                kind,
                design_id: design_id.to_string(),
            });
        }
        fs::remove_file(&path)
            .map_err(|e| LibraryError::Io(format!("failed to delete {}: {}", path.display(), e)))?;
        Ok(json!({
            "deleted": true,
            "design_id": design_id,
            "kind": USER_KIND,
        }))
    }

    pub fn save_example_rejected(&self, design_id: &str) -> LibraryError {
        LibraryError::ReadOnlyExample {
            design_id: design_id.to_string(),
        }
    }

    pub fn preview_migrate(&self, design_id: &str) -> Result<MigrationPreview, LibraryError> {
        let record = self.read_record(DesignKind::User, design_id)?;
        match record.schema_status {
            SchemaStatus::OlderSupported => {
                migration_preview(&record.design, &record.schema_version)
            }
            SchemaStatus::Current => Err(LibraryError::InvalidRequest(format!(
                "design {} already uses schema_version {}",
                design_id, CURRENT_DESIGN_SCHEMA_VERSION
            ))),
            SchemaStatus::UnsupportedNewer => Err(LibraryError::UnsupportedNewerSchema {
                design_id: design_id.to_string(),
                schema_version: record.schema_version,
            }),
            SchemaStatus::UnsupportedOther => Err(LibraryError::SchemaInvalid(format!(
                "design {} has unsupported schema_version {}",
                design_id, record.schema_version
            ))),
        }
    }

    pub fn confirm_migrate(&self, design_id: &str) -> Result<DesignRecord, LibraryError> {
        let record = self.read_record(DesignKind::User, design_id)?;
        if record.schema_status != SchemaStatus::OlderSupported {
            return self.preview_migrate(design_id).and_then(|_| {
                Err(LibraryError::InvalidRequest(
                    "confirm_migrate is only valid for an older supported schema_version"
                        .to_string(),
                ))
            });
        }
        let preview = migration_preview(&record.design, &record.schema_version)?;
        let mut migrated = record.design.clone();
        apply_migration(&mut migrated, design_id)?;
        validate_current_design(&migrated, design_id)?;
        let hash = compute_design_hash(&migrated)?;
        if let Some(obj) = migrated.as_object_mut() {
            obj.insert("content_hash".to_string(), Value::String(hash));
        }
        self.ensure_user_layout()?;
        let backup_name = format!(
            "{}.{}.json",
            design_id,
            chrono::Utc::now().format("%Y%m%dT%H%M%SZ")
        );
        let backup_path = self.backup_dir().join(backup_name);
        let original_path = self.user_file(design_id)?;
        fs::copy(&original_path, &backup_path).map_err(|e| {
            LibraryError::Io(format!(
                "failed to back up {} to {}: {}",
                original_path.display(),
                backup_path.display(),
                e
            ))
        })?;
        atomic_write_json(&original_path, &migrated)?;
        let mut saved = self.read_record(DesignKind::User, design_id)?;
        saved.migration = Some(MigrationPreview {
            file_mutated: true,
            requires_confirmation: false,
            ..preview
        });
        Ok(saved)
    }

    pub fn compute_hash_value(&self, design: &Value) -> Result<HashResponse, LibraryError> {
        Ok(HashResponse {
            content_hash: compute_design_hash(design)?,
            algorithm: "SHA-256".to_string(),
            canonicalization: "recursive_key_sort_excluding_top_level_content_hash".to_string(),
        })
    }

    pub fn is_dirty(
        &self,
        design: &Value,
        saved_hash: Option<&str>,
        design_id: Option<&str>,
    ) -> Result<DirtyResponse, LibraryError> {
        let current_hash = compute_design_hash(design)?;
        let resolved_saved = if let Some(hash) = saved_hash {
            Some(hash.to_string())
        } else if let Some(id) = design_id {
            match self.read_record(DesignKind::User, id) {
                Ok(record) => record.content_hash.or_else(|| {
                    record
                        .design
                        .get("content_hash")
                        .and_then(|v| v.as_str())
                        .map(|s| s.to_string())
                }),
                Err(LibraryError::NotFound { .. }) => None,
                Err(err) => return Err(err),
            }
        } else {
            design
                .get("content_hash")
                .and_then(|v| v.as_str())
                .map(|s| s.to_string())
        };
        let dirty = match &resolved_saved {
            Some(saved) => saved != &current_hash,
            None => true,
        };
        Ok(DirtyResponse {
            dirty,
            current_hash,
            saved_hash: resolved_saved,
            design_id: design_id.map(|s| s.to_string()),
        })
    }

    pub fn disk_snapshot(&self, path: Option<&Path>) -> Result<DiskSpaceSnapshot, LibraryError> {
        let target = path.unwrap_or(self.jobs_root.as_path());
        self.disk.snapshot(target)
    }

    pub fn pre_run_disk_check(
        &self,
        req: &DiskSpaceCheckRequest,
    ) -> Result<DiskSpaceCheckResult, LibraryError> {
        let path = req
            .path
            .as_ref()
            .map(PathBuf::from)
            .unwrap_or_else(|| self.jobs_root.clone());
        if let Some(parent) = path.parent() {
            let _ = fs::create_dir_all(parent);
        }
        let _ = fs::create_dir_all(&path);
        let snap = self.disk.snapshot(&path)?;
        let hdf5 = collect_hdf5_files(&self.jobs_root)?;
        let hdf5_bytes: u64 = hdf5.iter().map(|(_, size)| *size).sum();
        let (required_bytes, estimate_basis) = estimate_required_run_bytes(
            &self.jobs_root,
            req.preset.as_deref(),
            req.required_bytes,
            hdf5_bytes,
        )?;
        let warning_bytes = req
            .warning_bytes
            .unwrap_or_else(|| required_bytes.saturating_add(hdf5_bytes));
        let blocked = snap.free_bytes < required_bytes;
        let low_space_warning = snap.free_bytes < warning_bytes;
        let mut cleanup_suggestions = Vec::new();
        if hdf5_bytes > 0 {
            cleanup_suggestions.push(CleanupSuggestion {
                action: "compact_old_statepoint_hdf5".to_string(),
                detail: "Compact or archive old OpenMC statepoint HDF5 files under the jobs directory to reclaim measured disk space.".to_string(),
                reclaimable_bytes: hdf5_bytes,
                paths: hdf5.iter().map(|(p, _)| p.clone()).collect(),
            });
        }
        if low_space_warning {
            cleanup_suggestions.push(CleanupSuggestion {
                action: "free_disk_space_on_jobs_volume".to_string(),
                detail: format!(
                    "Free space on {} is {} bytes; required run space is {} bytes.",
                    path.display(),
                    snap.free_bytes,
                    required_bytes
                ),
                reclaimable_bytes: 0,
                paths: vec![path.to_string_lossy().to_string()],
            });
        }
        Ok(DiskSpaceCheckResult {
            path: snap.path,
            free_bytes: snap.free_bytes,
            total_bytes: snap.total_bytes,
            required_bytes,
            warning_bytes,
            preset: req.preset.clone(),
            estimate: req.required_bytes.is_none(),
            estimate_basis,
            blocked,
            low_space_warning,
            cleanup_suggestions,
            hdf5_file_count: hdf5.len() as u64,
            hdf5_bytes,
        })
    }

    fn dir_for(&self, kind: DesignKind) -> Result<PathBuf, LibraryError> {
        match kind {
            DesignKind::User => {
                reject_v1_path(&self.library_root)?;
                Ok(self.user_dir())
            }
            DesignKind::Example => {
                reject_v1_path(&self.example_root)?;
                Ok(self.example_root.clone())
            }
        }
    }

    fn user_file(&self, design_id: &str) -> Result<PathBuf, LibraryError> {
        resolve_design_path(&self.user_dir(), design_id)
    }

    fn example_file(&self, design_id: &str) -> Result<PathBuf, LibraryError> {
        resolve_design_path(&self.example_root, design_id)
    }

    fn read_record(&self, kind: DesignKind, design_id: &str) -> Result<DesignRecord, LibraryError> {
        validate_design_id(design_id)?;
        let path = match kind {
            DesignKind::User => self.user_file(design_id)?,
            DesignKind::Example => self.example_file(design_id)?,
        };
        if !path.is_file() {
            return Err(LibraryError::NotFound {
                kind,
                design_id: design_id.to_string(),
            });
        }
        let raw = fs::read_to_string(&path)
            .map_err(|e| LibraryError::Io(format!("failed to read {}: {}", path.display(), e)))?;
        let design: Value = serde_json::from_str(&raw).map_err(|e| {
            LibraryError::SchemaInvalid(format!("invalid JSON in {}: {}", path.display(), e))
        })?;
        reject_nulls(&design)?;
        let schema_version = schema_version_of(&design).unwrap_or_else(|_| "missing".to_string());
        let schema_status =
            classify_schema_version(&schema_version).unwrap_or(SchemaStatus::UnsupportedOther);
        let content_hash = design
            .get("content_hash")
            .and_then(|v| v.as_str())
            .map(|s| s.to_string());
        let mut record = DesignRecord {
            design_id: design_id.to_string(),
            kind: kind.as_str().to_string(),
            path: path.to_string_lossy().to_string(),
            schema_version: schema_version.clone(),
            schema_status,
            read_only: kind == DesignKind::Example
                || schema_status == SchemaStatus::UnsupportedNewer,
            usable_as_starter_template: false,
            run_blocked: schema_status != SchemaStatus::Current,
            content_hash,
            design,
            migration: None,
            error_code: None,
            error: None,
        };
        match schema_status {
            SchemaStatus::OlderSupported => {
                record.migration = Some(migration_preview(&record.design, &schema_version)?);
                record.error_code = Some("migration_required".to_string());
                record.error = Some(format!(
                    "design {} uses older schema_version {}; confirm migration before running",
                    design_id, schema_version
                ));
            }
            SchemaStatus::UnsupportedNewer => {
                record.error_code = Some("unsupported_newer_schema_version".to_string());
                record.error = Some(format!(
                    "design {} uses unsupported newer schema_version {}; file is preserved read-only and blocked from running",
                    design_id, schema_version
                ));
            }
            SchemaStatus::UnsupportedOther => {
                record.error_code = Some("schema_invalid".to_string());
                record.error = Some(format!(
                    "design {} has unsupported schema_version {}",
                    design_id, schema_version
                ));
                record.run_blocked = true;
            }
            SchemaStatus::Current => {}
        }
        Ok(record)
    }
}

pub fn default_v2_app_data_dir() -> PathBuf {
    #[cfg(windows)]
    {
        if let Ok(local) = std::env::var("LOCALAPPDATA") {
            if !local.trim().is_empty() {
                return PathBuf::from(local).join("reactor-sim-v2");
            }
        }
        if let Ok(appdata) = std::env::var("APPDATA") {
            if !appdata.trim().is_empty() {
                return PathBuf::from(appdata).join("reactor-sim-v2");
            }
        }
    }
    #[cfg(not(windows))]
    {
        if let Ok(xdg) = std::env::var("XDG_DATA_HOME") {
            if !xdg.trim().is_empty() {
                return PathBuf::from(xdg).join("reactor-sim-v2");
            }
        }
        if let Ok(home) = std::env::var("HOME") {
            if !home.trim().is_empty() {
                return PathBuf::from(home)
                    .join(".local")
                    .join("share")
                    .join("reactor-sim-v2");
            }
        }
    }
    std::env::temp_dir().join("reactor-sim-v2")
}

pub fn default_library_root() -> PathBuf {
    if let Ok(raw) = std::env::var("REACTOR_SIM_V2_LIBRARY_ROOT") {
        if !raw.trim().is_empty() {
            return PathBuf::from(raw);
        }
    }
    default_v2_app_data_dir().join("library")
}

pub fn default_example_root(repo_root: &Path) -> PathBuf {
    if let Ok(raw) = std::env::var("REACTOR_SIM_V2_EXAMPLE_DESIGNS_ROOT") {
        if !raw.trim().is_empty() {
            return PathBuf::from(raw);
        }
    }
    repo_root.join("data").join("benchmarks")
}

pub fn validate_design_id(design_id: &str) -> Result<(), LibraryError> {
    if design_id.is_empty() {
        return Err(LibraryError::InvalidDesignId(
            "design_id must be a non-empty string".to_string(),
        ));
    }
    if design_id.contains("..")
        || design_id.contains('/')
        || design_id.contains('\\')
        || design_id.contains('\0')
    {
        return Err(LibraryError::PathTraversal(format!(
            "design_id rejects path traversal: {}",
            design_id
        )));
    }
    let mut chars = design_id.chars();
    let Some(first) = chars.next() else {
        return Err(LibraryError::InvalidDesignId(
            "design_id must be a non-empty string".to_string(),
        ));
    };
    if !first.is_ascii_alphanumeric() {
        return Err(LibraryError::InvalidDesignId(format!(
            "design_id must start with an ASCII letter or digit: {}",
            design_id
        )));
    }
    if !design_id
        .chars()
        .all(|c| c.is_ascii_alphanumeric() || c == '.' || c == '_' || c == '-')
    {
        return Err(LibraryError::InvalidDesignId(format!(
            "design_id must match ^[A-Za-z0-9][A-Za-z0-9._-]*$: {}",
            design_id
        )));
    }
    Ok(())
}

pub fn compute_design_hash(design: &Value) -> Result<String, LibraryError> {
    let canonical = canonicalize_for_hash(design)?;
    let encoded = serde_json::to_vec(&canonical).map_err(|e| {
        LibraryError::SchemaInvalid(format!("failed to encode canonical design JSON: {}", e))
    })?;
    let mut hasher = Sha256::new();
    hasher.update(&encoded);
    Ok(hasher
        .finalize()
        .iter()
        .map(|b| format!("{:02x}", b))
        .collect())
}

pub fn canonicalize_for_hash(design: &Value) -> Result<Value, LibraryError> {
    let mut cloned = design.clone();
    if let Some(obj) = cloned.as_object_mut() {
        obj.remove("content_hash");
    }
    Ok(sort_value_keys(&cloned))
}

fn sort_value_keys(value: &Value) -> Value {
    match value {
        Value::Object(map) => {
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            let mut out = Map::new();
            for key in keys {
                out.insert(key.clone(), sort_value_keys(&map[key]));
            }
            Value::Object(out)
        }
        Value::Array(items) => Value::Array(items.iter().map(sort_value_keys).collect()),
        other => other.clone(),
    }
}

fn schema_version_of(design: &Value) -> Result<String, LibraryError> {
    design
        .get("schema_version")
        .and_then(|v| v.as_str())
        .map(|s| s.to_string())
        .ok_or_else(|| {
            LibraryError::SchemaInvalid("design is missing string field schema_version".to_string())
        })
}

pub fn classify_schema_version(raw: &str) -> Result<SchemaStatus, LibraryError> {
    if raw == "missing" {
        return Ok(SchemaStatus::UnsupportedOther);
    }
    let parsed = SchemaVersion::parse(raw)?;
    let current = SchemaVersion::parse(CURRENT_DESIGN_SCHEMA_VERSION)?;
    if parsed.as_tuple() == current.as_tuple() {
        return Ok(SchemaStatus::Current);
    }
    if parsed.as_tuple() > current.as_tuple() {
        return Ok(SchemaStatus::UnsupportedNewer);
    }
    if SUPPORTED_OLDER_SCHEMA_VERSIONS.contains(&raw) {
        return Ok(SchemaStatus::OlderSupported);
    }
    Ok(SchemaStatus::UnsupportedOther)
}

fn migration_preview(design: &Value, from_version: &str) -> Result<MigrationPreview, LibraryError> {
    let mut changes = vec![
        MigrationChange {
            field: "schema_version".to_string(),
            action: "set".to_string(),
            detail: format!(
                "schema_version changes from {} to {}",
                from_version, CURRENT_DESIGN_SCHEMA_VERSION
            ),
        },
        MigrationChange {
            field: "content_hash".to_string(),
            action: "recompute".to_string(),
            detail: "content_hash is recomputed from canonical JSON after migration".to_string(),
        },
    ];
    for field in REQUIRED_DESIGN_FIELDS {
        if design.get(*field).is_none() {
            changes.push(MigrationChange {
                field: (*field).to_string(),
                action: "missing_required_field".to_string(),
                detail: format!(
                    "required field {} is absent; migration will refuse to invent a value",
                    field
                ),
            });
        }
    }
    Ok(MigrationPreview {
        requires_confirmation: true,
        from_version: from_version.to_string(),
        to_version: CURRENT_DESIGN_SCHEMA_VERSION.to_string(),
        changes,
        file_mutated: false,
    })
}

fn apply_migration(design: &mut Value, design_id: &str) -> Result<(), LibraryError> {
    let obj = design.as_object_mut().ok_or_else(|| {
        LibraryError::SchemaInvalid("design file must be a JSON object".to_string())
    })?;
    for field in REQUIRED_DESIGN_FIELDS {
        if *field == "content_hash" || *field == "schema_version" || *field == "design_id" {
            continue;
        }
        if !obj.contains_key(*field) {
            return Err(LibraryError::SchemaInvalid(format!(
                "cannot migrate design {}: required field {} is missing and will not be invented",
                design_id, field
            )));
        }
    }
    obj.insert(
        "schema_version".to_string(),
        Value::String(CURRENT_DESIGN_SCHEMA_VERSION.to_string()),
    );
    obj.insert(
        "design_id".to_string(),
        Value::String(design_id.to_string()),
    );
    Ok(())
}

fn validate_current_design(design: &Value, design_id: &str) -> Result<(), LibraryError> {
    reject_nulls(design)?;
    let obj = design.as_object().ok_or_else(|| {
        LibraryError::SchemaInvalid("design file must be a JSON object".to_string())
    })?;
    for field in REQUIRED_DESIGN_FIELDS {
        if !obj.contains_key(*field) {
            return Err(LibraryError::SchemaInvalid(format!(
                "design is missing required field {}",
                field
            )));
        }
    }
    let file_id = obj
        .get("design_id")
        .and_then(|v| v.as_str())
        .ok_or_else(|| LibraryError::SchemaInvalid("design_id must be a string".to_string()))?;
    if file_id != design_id {
        return Err(LibraryError::InvalidDesignId(format!(
            "design_id {} does not match requested id {}",
            file_id, design_id
        )));
    }
    validate_design_id(file_id)?;
    let units = obj
        .get("units")
        .and_then(|v| v.as_str())
        .ok_or_else(|| LibraryError::SchemaInvalid("units must be a string".to_string()))?;
    if units != "nuclear-si" {
        return Err(LibraryError::SchemaInvalid(
            "units must be exactly nuclear-si".to_string(),
        ));
    }
    let version = obj
        .get("schema_version")
        .and_then(|v| v.as_str())
        .unwrap_or("");
    if version != CURRENT_DESIGN_SCHEMA_VERSION {
        return Err(LibraryError::SchemaInvalid(format!(
            "schema_version must be {} to save",
            CURRENT_DESIGN_SCHEMA_VERSION
        )));
    }
    Ok(())
}

fn reject_nulls(value: &Value) -> Result<(), LibraryError> {
    match value {
        Value::Null => Err(LibraryError::SchemaInvalid(
            "null values are rejected; undefined values and placeholders block a run".to_string(),
        )),
        Value::Array(items) => {
            for item in items {
                reject_nulls(item)?;
            }
            Ok(())
        }
        Value::Object(map) => {
            for item in map.values() {
                reject_nulls(item)?;
            }
            Ok(())
        }
        _ => Ok(()),
    }
}

fn resolve_design_path(root: &Path, design_id: &str) -> Result<PathBuf, LibraryError> {
    validate_design_id(design_id)?;
    reject_v1_path(root)?;
    let candidate = root.join(format!("{}{}", design_id, DESIGN_FILE_SUFFIX));
    if let Ok(canon_root) = root.canonicalize() {
        if candidate.exists() {
            let canon = candidate.canonicalize().map_err(|e| {
                LibraryError::Io(format!(
                    "failed to canonicalize {}: {}",
                    candidate.display(),
                    e
                ))
            })?;
            if !canon.starts_with(&canon_root) {
                return Err(LibraryError::PathTraversal(format!(
                    "resolved path {} escapes library root {}",
                    canon.display(),
                    canon_root.display()
                )));
            }
        }
    }
    Ok(candidate)
}

fn reject_v1_path(path: &Path) -> Result<(), LibraryError> {
    let lowered = path.to_string_lossy().to_ascii_lowercase();
    if lowered.contains("reactor-sim-v1")
        || lowered.contains("reactor_sim_v1")
        || lowered.contains("reactorsimv1")
        || lowered.contains("reactor sim v1")
    {
        return Err(LibraryError::V1PathRejected(format!(
            "path {} is outside Reactor Sim v2 isolation",
            path.display()
        )));
    }
    Ok(())
}

pub fn atomic_write_json(path: &Path, value: &Value) -> Result<(), LibraryError> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| {
            LibraryError::Io(format!(
                "failed to create directory {}: {}",
                parent.display(),
                e
            ))
        })?;
    }
    let tmp = path.with_extension("json.tmp");
    let encoded = serde_json::to_string_pretty(value)
        .map_err(|e| LibraryError::Io(format!("failed to serialize design JSON: {}", e)))?;
    {
        let mut file = fs::File::create(&tmp).map_err(|e| {
            LibraryError::Io(format!(
                "failed to create temp file {}: {}",
                tmp.display(),
                e
            ))
        })?;
        file.write_all(encoded.as_bytes()).map_err(|e| {
            LibraryError::Io(format!(
                "failed to write temp file {}: {}",
                tmp.display(),
                e
            ))
        })?;
        file.write_all(b"\n").map_err(|e| {
            LibraryError::Io(format!(
                "failed to finish temp file {}: {}",
                tmp.display(),
                e
            ))
        })?;
        file.sync_all().map_err(|e| {
            LibraryError::Io(format!("failed to sync temp file {}: {}", tmp.display(), e))
        })?;
    }
    atomic_replace(&tmp, path)?;
    Ok(())
}

fn atomic_replace(tmp: &Path, dest: &Path) -> Result<(), LibraryError> {
    #[cfg(windows)]
    {
        windows_replace_file(tmp, dest)
    }
    #[cfg(not(windows))]
    {
        fs::rename(tmp, dest).map_err(|e| {
            LibraryError::Io(format!(
                "failed to rename {} to {}: {}",
                tmp.display(),
                dest.display(),
                e
            ))
        })
    }
}

#[cfg(windows)]
fn windows_replace_file(tmp: &Path, dest: &Path) -> Result<(), LibraryError> {
    use std::os::windows::ffi::OsStrExt;
    const MOVEFILE_REPLACE_EXISTING: u32 = 0x1;
    const MOVEFILE_WRITE_THROUGH: u32 = 0x8;
    #[link(name = "kernel32")]
    extern "system" {
        fn MoveFileExW(
            lp_existing_file_name: *const u16,
            lp_new_file_name: *const u16,
            dw_flags: u32,
        ) -> i32;
    }
    fn wide(path: &Path) -> Vec<u16> {
        path.as_os_str()
            .encode_wide()
            .chain(std::iter::once(0))
            .collect()
    }
    let from = wide(tmp);
    let to = wide(dest);
    let ok = unsafe {
        MoveFileExW(
            from.as_ptr(),
            to.as_ptr(),
            MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH,
        )
    };
    if ok == 0 {
        return Err(LibraryError::Io(format!(
            "MoveFileExW failed replacing {} with {}",
            dest.display(),
            tmp.display()
        )));
    }
    Ok(())
}

fn collect_hdf5_files(root: &Path) -> Result<Vec<(String, u64)>, LibraryError> {
    let mut out = Vec::new();
    if !root.is_dir() {
        return Ok(out);
    }
    collect_hdf5_files_inner(root, &mut out)?;
    out.sort_by(|a, b| a.0.cmp(&b.0));
    Ok(out)
}

fn collect_hdf5_files_inner(dir: &Path, out: &mut Vec<(String, u64)>) -> Result<(), LibraryError> {
    let entries = fs::read_dir(dir)
        .map_err(|e| LibraryError::Io(format!("failed to list {}: {}", dir.display(), e)))?;
    for entry in entries {
        let entry =
            entry.map_err(|e| LibraryError::Io(format!("failed to read dir entry: {}", e)))?;
        let path = entry.path();
        if path.is_dir() {
            collect_hdf5_files_inner(&path, out)?;
            continue;
        }
        let ext = path
            .extension()
            .and_then(|e| e.to_str())
            .unwrap_or("")
            .to_ascii_lowercase();
        if HDF5_EXTENSIONS.contains(&ext.as_str()) {
            let size = fs::metadata(&path).map(|m| m.len()).unwrap_or(0);
            out.push((path.to_string_lossy().to_string(), size));
        }
    }
    Ok(())
}

fn directory_size_bytes(root: &Path) -> Result<u64, LibraryError> {
    if !root.exists() {
        return Ok(0);
    }
    let mut total = 0u64;
    directory_size_bytes_inner(root, &mut total)?;
    Ok(total)
}

fn directory_size_bytes_inner(path: &Path, total: &mut u64) -> Result<(), LibraryError> {
    if path.is_file() {
        *total = total.saturating_add(fs::metadata(path).map(|m| m.len()).unwrap_or(0));
        return Ok(());
    }
    if !path.is_dir() {
        return Ok(());
    }
    let entries = fs::read_dir(path)
        .map_err(|e| LibraryError::Io(format!("failed to list {}: {}", path.display(), e)))?;
    for entry in entries {
        let entry =
            entry.map_err(|e| LibraryError::Io(format!("failed to read dir entry: {}", e)))?;
        directory_size_bytes_inner(&entry.path(), total)?;
    }
    Ok(())
}

fn max_job_folder_bytes(jobs_root: &Path) -> Result<u64, LibraryError> {
    if !jobs_root.is_dir() {
        return Ok(0);
    }
    let mut max_size = 0u64;
    let entries = fs::read_dir(jobs_root).map_err(|e| {
        LibraryError::Io(format!(
            "failed to list jobs root {}: {}",
            jobs_root.display(),
            e
        ))
    })?;
    for entry in entries {
        let entry =
            entry.map_err(|e| LibraryError::Io(format!("failed to read dir entry: {}", e)))?;
        let path = entry.path();
        if path.is_dir() {
            max_size = max_size.max(directory_size_bytes(&path)?);
        }
    }
    Ok(max_size)
}

fn skeleton_job_bytes() -> Result<u64, LibraryError> {
    // Measure a real Playbook P.7 job folder created in a temporary directory.
    let root = std::env::temp_dir().join(format!(
        "reactor-sim-v2-disk-skeleton-{}",
        uuid::Uuid::new_v4().simple()
    ));
    let design = json!({
        "schema_version": CURRENT_DESIGN_SCHEMA_VERSION,
        "design_id": "disk-estimate",
        "name": "disk-estimate",
        "units": "nuclear-si",
        "archetype": "square_pin_lattice",
        "hierarchy": { "sub_parts": [] },
        "materials": { "references": [] },
        "thermal_hydraulics": {},
        "power_conversion": {},
    });
    let folder = crate::jobs::folder::JobFolder::initialize(&root, "disk-estimate", &design)
        .map_err(LibraryError::Io)?;
    let size = directory_size_bytes(&folder.root)?;
    let _ = fs::remove_dir_all(&root);
    Ok(size)
}

fn preset_output_multiplier(preset: Option<&str>) -> Result<u64, LibraryError> {
    // High runs the eigenvalue case plus the six reactivity-coefficient pairs
    // required by Rev 5 Section 2.5 / NN-27. Quick and Standard are one
    // eigenvalue job folder. The multiplier is a count of required job folders,
    // not a guessed byte size.
    match preset {
        None | Some("quick") | Some("standard") | Some("custom") => Ok(1),
        Some("high") => Ok(1 + 6),
        Some(other) => Err(LibraryError::InvalidRequest(format!(
            "unknown run preset {}",
            other
        ))),
    }
}

fn estimate_required_run_bytes(
    jobs_root: &Path,
    preset: Option<&str>,
    required_override: Option<u64>,
    hdf5_bytes: u64,
) -> Result<(u64, String), LibraryError> {
    if let Some(bytes) = required_override {
        return Ok((bytes, "caller_supplied_required_bytes".to_string()));
    }
    let skeleton = skeleton_job_bytes()?;
    let measured_max = max_job_folder_bytes(jobs_root)?;
    let per_job = skeleton.max(measured_max).max(hdf5_bytes);
    let multiplier = preset_output_multiplier(preset)?;
    let required = per_job.saturating_mul(multiplier);
    let basis = if measured_max > 0 {
        format!(
            "measured_max_job_folder_bytes={} skeleton_bytes={} preset_job_count={}",
            measured_max, skeleton, multiplier
        )
    } else {
        format!(
            "measured_p7_skeleton_bytes={} preset_job_count={}; no completed job folder is present to measure OpenMC output size",
            skeleton, multiplier
        )
    };
    Ok((required, basis))
}

fn existing_probe_path(path: &Path) -> PathBuf {
    if path.exists() {
        return path.to_path_buf();
    }
    let mut cursor = path.to_path_buf();
    while let Some(parent) = cursor.parent() {
        if parent.exists() {
            return parent.to_path_buf();
        }
        cursor = parent.to_path_buf();
    }
    path.to_path_buf()
}

fn system_disk_space(path: &Path) -> Result<DiskSpaceSnapshot, LibraryError> {
    let probe = existing_probe_path(path);
    #[cfg(windows)]
    {
        windows_disk_space(&probe)
    }
    #[cfg(target_os = "linux")]
    {
        linux_disk_space(&probe)
    }
    #[cfg(all(not(windows), not(target_os = "linux")))]
    {
        Err(LibraryError::DiskSpaceUnavailable(format!(
            "disk-space inspection is implemented for Linux and Windows; unsupported OS for {}",
            probe.display()
        )))
    }
}

#[cfg(target_os = "linux")]
fn linux_disk_space(path: &Path) -> Result<DiskSpaceSnapshot, LibraryError> {
    use std::ffi::CString;
    use std::os::unix::ffi::OsStrExt;

    #[repr(C)]
    struct Statvfs {
        f_bsize: u64,
        f_frsize: u64,
        f_blocks: u64,
        f_bfree: u64,
        f_bavail: u64,
        f_files: u64,
        f_ffree: u64,
        f_favail: u64,
        f_fsid: u64,
        f_flag: u64,
        f_namemax: u64,
        f_spare: [u64; 6],
    }

    extern "C" {
        fn statvfs(path: *const std::os::raw::c_char, buf: *mut Statvfs) -> i32;
    }

    let c_path = CString::new(path.as_os_str().as_bytes()).map_err(|_| {
        LibraryError::DiskSpaceUnavailable(format!(
            "path contains an interior NUL byte: {}",
            path.display()
        ))
    })?;
    let mut buf = Statvfs {
        f_bsize: 0,
        f_frsize: 0,
        f_blocks: 0,
        f_bfree: 0,
        f_bavail: 0,
        f_files: 0,
        f_ffree: 0,
        f_favail: 0,
        f_fsid: 0,
        f_flag: 0,
        f_namemax: 0,
        f_spare: [0; 6],
    };
    let rc = unsafe { statvfs(c_path.as_ptr(), &mut buf) };
    if rc != 0 {
        return Err(LibraryError::DiskSpaceUnavailable(format!(
            "statvfs failed for {}",
            path.display()
        )));
    }
    let frsize = if buf.f_frsize == 0 {
        buf.f_bsize
    } else {
        buf.f_frsize
    };
    Ok(DiskSpaceSnapshot {
        path: path.to_string_lossy().to_string(),
        free_bytes: buf.f_bavail.saturating_mul(frsize),
        total_bytes: buf.f_blocks.saturating_mul(frsize),
        provider: "linux_statvfs".to_string(),
    })
}

#[cfg(windows)]
fn windows_disk_space(path: &Path) -> Result<DiskSpaceSnapshot, LibraryError> {
    use std::os::windows::ffi::OsStrExt;

    #[link(name = "kernel32")]
    extern "system" {
        fn GetDiskFreeSpaceExW(
            lp_directory_name: *const u16,
            lp_free_bytes_available_to_caller: *mut u64,
            lp_total_number_of_bytes: *mut u64,
            lp_total_number_of_free_bytes: *mut u64,
        ) -> i32;
    }

    let wide: Vec<u16> = path
        .as_os_str()
        .encode_wide()
        .chain(std::iter::once(0))
        .collect();
    let mut free_available = 0u64;
    let mut total = 0u64;
    let mut total_free = 0u64;
    let ok = unsafe {
        GetDiskFreeSpaceExW(
            wide.as_ptr(),
            &mut free_available,
            &mut total,
            &mut total_free,
        )
    };
    if ok == 0 {
        return Err(LibraryError::DiskSpaceUnavailable(format!(
            "GetDiskFreeSpaceExW failed for {}",
            path.display()
        )));
    }
    Ok(DiskSpaceSnapshot {
        path: path.to_string_lossy().to_string(),
        free_bytes: free_available,
        total_bytes: total,
        provider: "windows_GetDiskFreeSpaceExW".to_string(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn sample_design(design_id: &str, version: &str) -> Value {
        json!({
            "schema_version": version,
            "design_id": design_id,
            "name": "library-unit",
            "units": "nuclear-si",
            "archetype": "square_pin_lattice",
            "hierarchy": { "sub_parts": [] },
            "materials": { "references": [] },
            "thermal_hydraulics": {},
            "power_conversion": {},
            "content_hash": "0".repeat(64),
        })
    }

    fn temp_library() -> (DesignLibrary, PathBuf) {
        let root = std::env::temp_dir().join(format!(
            "reactor-sim-v2-library-{}",
            uuid::Uuid::new_v4().simple()
        ));
        let lib = DesignLibrary::new(
            root.join("library"),
            root.join("examples"),
            root.join("jobs"),
        );
        (lib, root)
    }

    #[test]
    fn canonical_hash_is_key_order_independent() {
        let a = json!({"b": 1, "a": {"d": 2, "c": 3}, "content_hash": "aa"});
        let b = json!({"a": {"c": 3, "d": 2}, "content_hash": "bb", "b": 1});
        assert_eq!(
            compute_design_hash(&a).unwrap(),
            compute_design_hash(&b).unwrap()
        );
    }

    #[test]
    fn rejects_path_traversal_design_ids() {
        assert!(validate_design_id("../secret").is_err());
        assert!(validate_design_id("foo/bar").is_err());
        assert!(validate_design_id("ok-id.1").is_ok());
    }

    #[test]
    fn save_load_roundtrip_pretty_json_and_hash() {
        let (lib, root) = temp_library();
        let saved = lib
            .save_design("core-a", sample_design("core-a", "1.0.0"))
            .unwrap();
        assert_eq!(saved.schema_status, SchemaStatus::Current);
        let raw = fs::read_to_string(lib.user_dir().join("core-a.json")).unwrap();
        assert!(raw.contains('\n'));
        assert!(raw.contains("\"schema_version\""));
        let loaded = lib.get_design(DesignKind::User, "core-a").unwrap();
        assert_eq!(loaded.content_hash, saved.content_hash);
        let dirty = lib
            .is_dirty(
                &loaded.design,
                loaded.content_hash.as_deref(),
                Some("core-a"),
            )
            .unwrap();
        assert!(!dirty.dirty);
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn older_schema_preview_does_not_mutate_until_confirm() {
        let (lib, root) = temp_library();
        lib.ensure_user_layout().unwrap();
        let path = lib.user_dir().join("legacy.json");
        let design = sample_design("legacy", "0.1.0");
        fs::write(&path, serde_json::to_string_pretty(&design).unwrap()).unwrap();
        let preview = lib.preview_migrate("legacy").unwrap();
        assert!(preview.requires_confirmation);
        assert!(!preview.file_mutated);
        let still = fs::read_to_string(&path).unwrap();
        assert!(still.contains("0.1.0"));
        let migrated = lib.confirm_migrate("legacy").unwrap();
        assert_eq!(migrated.schema_version, "1.0.0");
        let backups: Vec<_> = fs::read_dir(lib.backup_dir()).unwrap().flatten().collect();
        assert_eq!(backups.len(), 1);
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn newer_schema_is_read_only_and_blocked() {
        let (lib, root) = temp_library();
        lib.ensure_user_layout().unwrap();
        let path = lib.user_dir().join("future.json");
        fs::write(
            &path,
            serde_json::to_string_pretty(&sample_design("future", "2.0.0")).unwrap(),
        )
        .unwrap();
        let loaded = lib.get_design(DesignKind::User, "future").unwrap();
        assert_eq!(loaded.schema_status, SchemaStatus::UnsupportedNewer);
        assert!(loaded.read_only);
        assert!(loaded.run_blocked);
        assert_eq!(
            loaded.error_code.as_deref(),
            Some("unsupported_newer_schema_version")
        );
        let err = lib
            .save_design("future", sample_design("future", "2.0.0"))
            .unwrap_err();
        assert_eq!(err.error_code(), "unsupported_newer_schema_version");
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn example_designs_are_read_only() {
        let (lib, root) = temp_library();
        fs::create_dir_all(&lib.example_root).unwrap();
        fs::write(
            lib.example_root.join("bench.json"),
            serde_json::to_string_pretty(&sample_design("bench", "1.0.0")).unwrap(),
        )
        .unwrap();
        let listed = lib.list_designs(DesignKind::Example).unwrap();
        assert_eq!(listed.len(), 1);
        assert!(listed[0].read_only);
        assert!(!listed[0].usable_as_starter_template);
        let err = lib.save_example_rejected("bench");
        assert_eq!(err.http_status(), 403);
        let del = lib.delete_design(DesignKind::Example, "bench").unwrap_err();
        assert_eq!(del.error_code(), "example_design_read_only");
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn disk_check_blocks_when_free_space_is_below_required() {
        let (mut lib, root) = temp_library();
        lib.set_disk_provider(Arc::new(FixedDiskSpaceProvider {
            free_bytes: 10,
            total_bytes: 100,
        }));
        let result = lib
            .pre_run_disk_check(&DiskSpaceCheckRequest {
                preset: Some("quick".to_string()),
                required_bytes: Some(50),
                warning_bytes: Some(80),
                path: None,
            })
            .unwrap();
        assert!(result.blocked);
        assert!(result.low_space_warning);
        let _ = fs::remove_dir_all(root);
    }
}
