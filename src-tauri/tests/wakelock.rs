use reactor_sim_v2::resources::WakeLockManager;

#[test]
fn wakelock_raii_guard_engages_and_releases_cleanly() {
    let manager = WakeLockManager::new();
    assert!(!manager.is_engaged());
    assert_eq!(manager.active_count(), 0);

    {
        let g1 = manager.acquire("run-1").expect("acquire g1");
        assert!(manager.is_engaged());
        assert_eq!(manager.active_count(), 1);
        assert_eq!(g1.run_id(), "run-1");

        {
            let mut g2 = manager.acquire("run-2").expect("acquire g2");
            assert!(manager.is_engaged());
            assert_eq!(manager.active_count(), 2);

            // Explicit release is idempotent
            g2.release();
            g2.release();
            assert!(manager.is_engaged());
            assert_eq!(manager.active_count(), 1);
        }

        // Dropping g2 after explicit release must not double-decrement
        assert!(manager.is_engaged());
        assert_eq!(manager.active_count(), 1);
    }

    // Dropping last guard releases OS wake-lock
    assert!(!manager.is_engaged());
    assert_eq!(manager.active_count(), 0);
}
