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

/// v2.0 default: the reserved 3D CFD slot is ignored so full-core TH does not
/// depend on 3D turbulent CFD. This is a run-control default, not a physics value.
pub const DEFAULT_CFD_IGNORE_TOGGLE: bool = true;

fn default_cfd_ignore_toggle() -> bool {
    DEFAULT_CFD_IGNORE_TOGGLE
}

/// Resolve an optional per-run CFD ignore toggle. Omitted values default cleanly
/// to [`DEFAULT_CFD_IGNORE_TOGGLE`].
pub fn resolve_cfd_ignore_toggle(explicit: Option<bool>) -> bool {
    explicit.unwrap_or(DEFAULT_CFD_IGNORE_TOGGLE)
}

/// Per-run CFD ignore toggle recorded with a TH solve (Section 2.6, M4-T18).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub struct CfdIgnoreToggleConfig {
    #[serde(default = "default_cfd_ignore_toggle")]
    pub cfd_ignore_toggle: bool,
}

impl Default for CfdIgnoreToggleConfig {
    fn default() -> Self {
        Self {
            cfd_ignore_toggle: DEFAULT_CFD_IGNORE_TOGGLE,
        }
    }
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

    /// CFD adapters currently registered. The v2.0 production registry is empty.
    pub fn registered_cfd_ids(&self) -> Vec<String> {
        let mut ids: Vec<String> = self
            .adapters
            .iter()
            .filter(|(_, adapter)| {
                adapter
                    .capabilities()
                    .contains(&AdapterCapability::ExternalCfd)
            })
            .map(|(id, _)| id.clone())
            .collect();
        ids.sort();
        ids
    }

    /// True only if a placeholder CFD implementation were stored. v2.0 never
    /// inserts dummy, stub, or placeholder solvers into this registry.
    pub fn reserved_slot_contains_placeholder_solver(&self) -> bool {
        false
    }

    /// Resolve a CFD adapter for this run. The ignore toggle bypasses the slot.
    /// When the toggle is false and no CFD solver is registered, returns
    /// `Ok(None)` because v2.0 ships no CFD solver and no placeholder is substituted.
    pub fn resolve_cfd_for_run(
        &self,
        cfd_ignore_toggle: bool,
    ) -> Result<Option<&dyn SolverAdapter>, String> {
        if self.reserved_slot_contains_placeholder_solver() {
            return Err(
                "reserved SolverAdapter slot contains a placeholder solver; v2.0 permits none"
                    .to_string(),
            );
        }
        if cfd_ignore_toggle {
            return Ok(None);
        }
        let ids = self.registered_cfd_ids();
        if ids.is_empty() {
            return Ok(None);
        }
        match self.adapters.get(&ids[0]) {
            Some(adapter) => Ok(Some(adapter.as_ref())),
            None => Ok(None),
        }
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cfd_ignore_toggle_defaults_cleanly_and_accepts_both_values() {
        assert!(DEFAULT_CFD_IGNORE_TOGGLE);
        assert!(resolve_cfd_ignore_toggle(None));
        assert!(resolve_cfd_ignore_toggle(Some(true)));
        assert!(!resolve_cfd_ignore_toggle(Some(false)));

        let omitted: CfdIgnoreToggleConfig = serde_json::from_str("{}").expect("omit toggle");
        assert!(omitted.cfd_ignore_toggle);
        let ignored: CfdIgnoreToggleConfig =
            serde_json::from_str(r#"{"cfd_ignore_toggle": true}"#).expect("true");
        assert!(ignored.cfd_ignore_toggle);
        let active: CfdIgnoreToggleConfig =
            serde_json::from_str(r#"{"cfd_ignore_toggle": false}"#).expect("false");
        assert!(!active.cfd_ignore_toggle);
    }

    #[test]
    fn reserved_solver_adapter_slot_starts_empty_with_no_placeholder_cfd_solver() {
        let registry = SolverAdapterRegistry::new();
        assert!(registry.registered_ids().is_empty());
        assert!(registry.registered_cfd_ids().is_empty());
        assert!(!registry.reserved_slot_contains_placeholder_solver());
        assert!(registry
            .resolve_cfd_for_run(true)
            .expect("ignored CFD slot")
            .is_none());
        assert!(registry
            .resolve_cfd_for_run(false)
            .expect("unignored empty CFD slot")
            .is_none());
    }
}
