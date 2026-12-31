use reactor_sim_v2::jobs::checkpoint::checkpoint_file_path;
use reactor_sim_v2::jobs::events::read_events_jsonl;
use reactor_sim_v2::resources::memory::{MemorySnapshot, MIN_RAM_CAP_BYTES};
use reactor_sim_v2::state::{AppState, CreateRunRequest, RunState};
use reactor_sim_v2::watchdog::MemorySampler;
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

struct FixedSampler(MemorySnapshot);

impl MemorySampler for FixedSampler {
    fn sample(&self) -> Result<MemorySnapshot, String> {
        Ok(self.0)
    }
}

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("src-tauri parent")
        .to_path_buf()
}

#[tokio::test]
async fn live_watchdog_pauses_and_prompts_without_cancelling() {
    let jobs_root = std::env::temp_dir().join(format!(
        "reactor-sim-v2-wd-live-{}",
        uuid::Uuid::new_v4().simple()
    ));
    let mut state = AppState::new(
        "127.0.0.1:18420".to_string(),
        repo_root(),
        jobs_root.clone(),
    );

    let total = {
        let policy = state.resource_policy.read().await;
        policy.memory.total_ram_bytes.max(MIN_RAM_CAP_BYTES * 2)
    };
    {
        let mut policy = state.resource_policy.write().await;
        policy.memory = policy
            .memory
            .clone()
            .with_custom_cap(MIN_RAM_CAP_BYTES)
            .expect("minimum RAM cap");
    }

    let over_used = MIN_RAM_CAP_BYTES + 1;
    let available = total.saturating_sub(over_used);
    state.set_memory_sampler(Arc::new(FixedSampler(MemorySnapshot::new(total, available))));

    let run = state
        .create_and_launch_run(CreateRunRequest {
            mode: "checkpoint_loop".to_string(),
            run_id: Some("run-wd-live-1".to_string()),
            input_design: None,
            quality: None,
            run_config: None,
        })
        .await
        .expect("launch checkpoint_loop");
    tokio::time::sleep(Duration::from_millis(250)).await;

    state
        .poll_memory_watchdog()
        .await
        .expect("watchdog tick over cap");

    let paused = state.get_run("run-wd-live-1").await.expect("run record");
    assert_eq!(paused.status, RunState::Paused);
    assert!(!paused.interrupted);
    let job_dir = PathBuf::from(&run.job_dir);
    assert!(checkpoint_file_path(&job_dir).exists());

    state
        .poll_memory_watchdog()
        .await
        .expect("watchdog tick while paused");
    let still_paused = state.get_run("run-wd-live-1").await.expect("run record");
    assert_eq!(still_paused.status, RunState::Paused);

    let events = read_events_jsonl(&job_dir.join("events.jsonl")).expect("events");
    assert!(events.iter().any(|ev| {
        ev.stage == "memory_watchdog"
            && ev.payload["kind"] == "ram_cap_exceeded_pause_checkpoint"
    }));
    assert!(events.iter().any(|ev| {
        ev.stage == "memory_watchdog" && ev.payload["kind"] == "ram_above_cap_while_paused"
    }));
    assert!(!events.iter().any(|ev| ev.stage == "cancelled"));

    let _ = state.cancel_run("run-wd-live-1").await;
    let _ = std::fs::remove_dir_all(&jobs_root);
}
