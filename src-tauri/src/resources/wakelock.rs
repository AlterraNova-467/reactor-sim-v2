use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

#[cfg(target_os = "windows")]
mod os_wakelock {
    const ES_CONTINUOUS: u32 = 0x8000_0000;
    const ES_SYSTEM_REQUIRED: u32 = 0x0000_0001;

    extern "system" {
        fn SetThreadExecutionState(es_flags: u32) -> u32;
    }

    pub fn set_system_wakelock(active: bool) -> Result<(), String> {
        let flags = if active {
            ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        } else {
            ES_CONTINUOUS
        };
        let prev = unsafe { SetThreadExecutionState(flags) };
        if prev == 0 {
            return Err("SetThreadExecutionState returned 0".to_string());
        }
        Ok(())
    }
}

#[cfg(not(target_os = "windows"))]
mod os_wakelock {
    pub fn set_system_wakelock(_active: bool) -> Result<(), String> {
        Ok(())
    }
}

#[derive(Debug, Default)]
struct WakeLockInner {
    active_runs: Mutex<usize>,
    engaged: AtomicBool,
    generation: AtomicU64,
}

/// Reference-counted system wake-lock manager.
/// Keeps the system awake while at least one simulation run is active, and releases
/// immediately when the last active run finishes, pauses, or is cancelled.
#[derive(Debug, Clone, Default)]
pub struct WakeLockManager {
    inner: Arc<WakeLockInner>,
}

impl WakeLockManager {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn acquire(&self, run_id: impl Into<String>) -> Result<WakeLockGuard, String> {
        let mut count = self
            .inner
            .active_runs
            .lock()
            .map_err(|_| "wakelock mutex poisoned".to_string())?;
        if *count == 0 {
            os_wakelock::set_system_wakelock(true)?;
            self.inner.engaged.store(true, Ordering::SeqCst);
        }
        *count += 1;
        Ok(WakeLockGuard {
            manager: self.clone(),
            run_id: run_id.into(),
            generation: self.inner.generation.load(Ordering::SeqCst),
            released: false,
        })
    }

    fn release_one(&self, generation: u64) {
        if generation != self.inner.generation.load(Ordering::SeqCst) {
            return;
        }
        if let Ok(mut count) = self.inner.active_runs.lock() {
            if generation != self.inner.generation.load(Ordering::SeqCst) {
                return;
            }
            if *count > 0 {
                *count -= 1;
                if *count == 0 {
                    let _ = os_wakelock::set_system_wakelock(false);
                    self.inner.engaged.store(false, Ordering::SeqCst);
                }
            }
        }
    }

    pub fn force_release_all(&self) {
        if let Ok(mut count) = self.inner.active_runs.lock() {
            *count = 0;
            self.inner.generation.fetch_add(1, Ordering::SeqCst);
            let _ = os_wakelock::set_system_wakelock(false);
            self.inner.engaged.store(false, Ordering::SeqCst);
        }
    }

    pub fn active_count(&self) -> usize {
        self.inner.active_runs.lock().map(|g| *g).unwrap_or(0)
    }

    pub fn is_engaged(&self) -> bool {
        self.inner.engaged.load(Ordering::SeqCst)
    }
}

/// RAII guard that releases one wake-lock reference on explicit release or Drop.
#[derive(Debug)]
pub struct WakeLockGuard {
    manager: WakeLockManager,
    run_id: String,
    generation: u64,
    released: bool,
}

impl WakeLockGuard {
    pub fn run_id(&self) -> &str {
        &self.run_id
    }

    pub fn release(&mut self) {
        if !self.released {
            self.released = true;
            self.manager.release_one(self.generation);
        }
    }
}

impl Drop for WakeLockGuard {
    fn drop(&mut self) {
        self.release();
    }
}
