use serde::{Deserialize, Serialize};
use std::collections::HashMap;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum AdapterCapability {
    Neutronics,
    Depletion,
    ThermalHydraulics,
    ExternalCfd,
}

/// Reserved extension contract for external or future physics adapters (Later scope).
/// Zero fake future solver stubs are registered in v2.0 MVP.
pub trait SolverAdapter: Send + Sync {
    fn adapter_id(&self) -> &str;
    fn capabilities(&self) -> &[AdapterCapability];
    fn validate_slot(&self) -> Result<(), String>;
}

/// Per-run SolverAdapter slot configuration with an explicit ignore toggle.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SolverAdapterSlotConfig {
    pub adapter_id: String,
    #[serde(default, alias = "ignore")]
    pub ignore_for_run: bool,
}

impl SolverAdapterSlotConfig {
    pub fn new(adapter_id: impl Into<String>, ignore_for_run: bool) -> Result<Self, String> {
        let id = adapter_id.into();
        if id.trim().is_empty() {
            return Err("adapter_id must not be empty".to_string());
        }
        Ok(Self {
            adapter_id: id,
            ignore_for_run,
        })
    }
}

/// Registry for reserved SolverAdapter slots. Starts empty with zero fake stubs.
#[derive(Default)]
pub struct SolverAdapterRegistry {
    adapters: HashMap<String, Box<dyn SolverAdapter>>,
}

impl SolverAdapterRegistry {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn register(&mut self, adapter: Box<dyn SolverAdapter>) -> Result<(), String> {
        let id = adapter.adapter_id().trim().to_string();
        if id.is_empty() {
            return Err("cannot register SolverAdapter with empty adapter_id".to_string());
        }
        if self.adapters.contains_key(&id) {
            return Err(format!("SolverAdapter already registered: {}", id));
        }
        adapter.validate_slot()?;
        self.adapters.insert(id, adapter);
        Ok(())
    }

    pub fn registered_ids(&self) -> Vec<String> {
        let mut ids: Vec<String> = self.adapters.keys().cloned().collect();
        ids.sort();
        ids
    }

    /// Resolve the adapter for a run. Returns Ok(None) when no slot is configured
    /// or when the per-run ignore_for_run toggle is enabled.
    pub fn resolve_for_run(
        &self,
        slot: Option<&SolverAdapterSlotConfig>,
    ) -> Result<Option<&dyn SolverAdapter>, String> {
        let Some(cfg) = slot else {
            return Ok(None);
        };
        if cfg.ignore_for_run {
            return Ok(None);
        }
        match self.adapters.get(&cfg.adapter_id) {
            Some(adapter) => Ok(Some(adapter.as_ref())),
            None => Err(format!(
                "solver adapter not registered: {} (set ignore_for_run=true to bypass for this run)",
                cfg.adapter_id
            )),
        }
    }
}
