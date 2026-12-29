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

#[test]
fn wakelock_force_release_does_not_decrement_a_later_acquire() {
    let manager = WakeLockManager::new();
    let stale = manager.acquire("run-stale").expect("acquire stale");
    assert_eq!(manager.active_count(), 1);

    manager.force_release_all();
    assert_eq!(manager.active_count(), 0);
    assert!(!manager.is_engaged());

    let current = manager.acquire("run-current").expect("acquire current");
    assert_eq!(manager.active_count(), 1);
    assert!(manager.is_engaged());

    drop(stale);
    assert_eq!(
        manager.active_count(),
        1,
        "dropping a pre-force-release guard must not decrement a later acquire"
    );
    assert!(manager.is_engaged());

    drop(current);
    assert_eq!(manager.active_count(), 0);
    assert!(!manager.is_engaged());
}
