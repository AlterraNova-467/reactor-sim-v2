use reactor_sim_v2::resources::{
    detect_system_memory, CpuPolicy, CpuPriority, MemoryPolicy, ResourcePolicy,
    RESERVED_OS_RAM_BYTES,
};
use reactor_sim_v2::solver_runner::WorkerSpec;
use std::path::PathBuf;

#[test]
fn resources_ram_cap_defaults_to_detected_minus_6_gib() {
    let snap = detect_system_memory().expect("system memory detection must succeed");
    assert!(snap.total_bytes > 0);
    assert!(snap.available_bytes <= snap.total_bytes);

    let policy = MemoryPolicy::default_for_total(32 * 1024 * 1024 * 1024);
    assert_eq!(policy.cap_bytes, 26 * 1024 * 1024 * 1024);
    assert_eq!(policy.reserved_os_bytes, RESERVED_OS_RAM_BYTES);

    let configured = policy
        .with_custom_cap(20 * 1024 * 1024 * 1024)
        .expect("custom cap within bounds should succeed");
    assert_eq!(configured.cap_bytes, 20 * 1024 * 1024 * 1024);

    assert!(configured.clone().with_custom_cap(40 * 1024 * 1024 * 1024).is_err());
    assert!(configured.with_custom_cap(128 * 1024 * 1024).is_err());
}

#[test]
fn resources_cpu_policy_default_vs_low_priority() {
    let normal = CpuPolicy::new(16, false);
    assert_eq!(normal.effective_threads, 16);
    assert_eq!(normal.priority, CpuPriority::Normal);
    assert_eq!(normal.env_vars().get("OMP_NUM_THREADS").map(String::as_str), Some("16"));
    assert_eq!(normal.env_vars().get("OPENMC_THREADS").map(String::as_str), Some("16"));
    assert_eq!(normal.worker_args(), vec!["--threads", "16"]);

    let low = CpuPolicy::new(16, true);
    assert_eq!(low.effective_threads, 8);
    assert_eq!(low.priority, CpuPriority::Low);
    assert_eq!(low.env_vars().get("OMP_NUM_THREADS").map(String::as_str), Some("8"));
    assert_eq!(low.env_vars().get("OPENMC_THREADS").map(String::as_str), Some("8"));
    assert_eq!(low.worker_args(), vec!["--threads", "8", "--low-priority"]);

    // Single-core floor check
    let single_low = CpuPolicy::new(1, true);
    assert_eq!(single_low.effective_threads, 1);
    assert_eq!(single_low.priority, CpuPriority::Low);

    let spec = WorkerSpec::new(
        PathBuf::from("physics/worker/main.py"),
        PathBuf::from("jobs/r1"),
        vec!["--mode".to_string(), "probe".to_string()],
    )
    .with_cpu_policy(&low);
    assert_eq!(spec.env.get("OMP_NUM_THREADS").map(String::as_str), Some("8"));
    assert!(spec.args.contains(&"--low-priority".to_string()));
}

#[test]
fn resources_policy_system_builder() {
    let policy = ResourcePolicy::default_from_system().with_low_priority(true);
    assert_eq!(policy.cpu.priority, CpuPriority::Low);
    assert!(policy.cpu.effective_threads >= 1);
    assert!(policy.memory.cap_bytes > 0);
}
