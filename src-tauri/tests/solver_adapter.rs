use reactor_sim_v2::solver_adapter::{
    AdapterCapability, SolverAdapter, SolverAdapterRegistry, SolverAdapterSlotConfig,
};

struct ExternalThermalAdapter {
    id: String,
    caps: Vec<AdapterCapability>,
}

impl SolverAdapter for ExternalThermalAdapter {
    fn adapter_id(&self) -> &str {
        &self.id
    }

    fn capabilities(&self) -> &[AdapterCapability] {
        &self.caps
    }

    fn validate_slot(&self) -> Result<(), String> {
        Ok(())
    }
}

#[test]
fn solver_adapter_registry_starts_empty_and_respects_per_run_ignore_toggle() {
    let mut registry = SolverAdapterRegistry::new();
    // Zero fake future solver stubs in v2.0 MVP
    assert!(registry.registered_ids().is_empty());

    // No slot configured -> Ok(None)
    assert!(registry.resolve_for_run(None).expect("none slot").is_none());

    // Missing adapter with ignore_for_run=false -> Err
    let active_missing = SolverAdapterSlotConfig::new("external-cfd-v1", false).unwrap();
    assert!(registry.resolve_for_run(Some(&active_missing)).is_err());

    // Missing adapter with ignore_for_run=true -> cleanly bypassed
    let ignored_missing = SolverAdapterSlotConfig::new("external-cfd-v1", true).unwrap();
    assert!(registry
        .resolve_for_run(Some(&ignored_missing))
        .expect("ignored slot should bypass")
        .is_none());

    // Register a real adapter and verify resolution + per-run ignore override
    registry
        .register(Box::new(ExternalThermalAdapter {
            id: "external-cfd-v1".to_string(),
            caps: vec![AdapterCapability::ExternalCfd, AdapterCapability::ThermalHydraulics],
        }))
        .expect("register adapter");
    assert_eq!(registry.registered_ids(), vec!["external-cfd-v1"]);

    let resolved = registry
        .resolve_for_run(Some(&active_missing))
        .expect("resolve registered")
        .expect("adapter should be returned");
    assert_eq!(resolved.adapter_id(), "external-cfd-v1");
    assert_eq!(resolved.capabilities().len(), 2);

    // Per-run ignore toggle bypasses even a registered adapter
    assert!(registry
        .resolve_for_run(Some(&ignored_missing))
        .expect("ignored registered adapter")
        .is_none());

    // Deserializes design.schema.json alias "ignore" cleanly
    let parsed: SolverAdapterSlotConfig =
        serde_json::from_str(r#"{"adapter_id": "external-cfd-v1", "ignore": true}"#)
            .expect("parse schema alias");
    assert!(parsed.ignore_for_run);
}
