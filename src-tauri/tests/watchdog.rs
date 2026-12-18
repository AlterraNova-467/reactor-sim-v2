use reactor_sim_v2::jobs::events::EventType;
use reactor_sim_v2::resources::memory::{MemoryPolicy, MemorySnapshot};
use reactor_sim_v2::watchdog::{MemorySampler, MemoryWatchdog, WatchdogAction, WatchdogRunPhase};

struct FixedSampler(MemorySnapshot);

impl MemorySampler for FixedSampler {
    fn sample(&self) -> Result<MemorySnapshot, String> {
        Ok(self.0)
    }
}

#[test]
fn watchdog_warns_pauses_checkpoints_and_prompts_without_cancelling() {
    let gib = 1024 * 1024 * 1024_u64;
    let total = 32 * gib;
    let policy = MemoryPolicy::default_for_total(total); // cap = 26 GiB, warn at 90% = 23.4 GiB
    let mut watchdog = MemoryWatchdog::new(policy);

    // 1. Healthy usage (12 GiB used) -> Ok
    let ok_snap = MemorySnapshot::new(total, total - 12 * gib);
    assert_eq!(
        watchdog.evaluate(WatchdogRunPhase::Running, &ok_snap),
        WatchdogAction::Ok
    );

    // 2. Approaching cap (24 GiB used) -> Warn
    let warn_snap = MemorySnapshot::new(total, total - 24 * gib);
    let warn_action = watchdog.evaluate(WatchdogRunPhase::Running, &warn_snap);
    assert!(matches!(warn_action, WatchdogAction::Warn { .. }));
    let warn_ev = watchdog
        .to_worker_event("run-wd-1", &warn_action)
        .expect("warn action should emit worker event");
    assert_eq!(warn_ev.event_type, EventType::Warning);

    // 3. Exceeds cap while running (27 GiB used) -> PauseAndCheckpoint (NEVER cancels)
    let over_snap = MemorySnapshot::new(total, total - 27 * gib);
    let pause_action = watchdog
        .poll_with_sampler(WatchdogRunPhase::Running, &FixedSampler(over_snap))
        .expect("poll must succeed");
    assert!(matches!(
        pause_action,
        WatchdogAction::PauseAndCheckpoint { .. }
    ));
    assert_eq!(watchdog.pauses_triggered, 1);

    // 4. Remains above cap while paused -> PromptUserRamAboveCap
    let prompt_action = watchdog.evaluate(WatchdogRunPhase::Paused, &over_snap);
    assert!(matches!(
        prompt_action,
        WatchdogAction::PromptUserRamAboveCap { .. }
    ));
    assert!(watchdog.user_prompt_pending);
    let prompt_ev = watchdog
        .to_worker_event("run-wd-1", &prompt_action)
        .expect("prompt action should emit warning event");
    assert_eq!(prompt_ev.payload["user_action_required"], true);

    // 5. RAM drops below cap while paused -> clears prompt
    let recovered = watchdog.evaluate(WatchdogRunPhase::Paused, &ok_snap);
    assert_eq!(recovered, WatchdogAction::Ok);
    assert!(!watchdog.user_prompt_pending);
}
