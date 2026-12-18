pub mod cpu;
pub mod memory;
pub mod wakelock;

use serde::{Deserialize, Serialize};

pub use cpu::{CpuPolicy, CpuPriority};
pub use memory::{detect_system_memory, MemoryPolicy, MemorySnapshot, RESERVED_OS_RAM_BYTES};
pub use wakelock::{WakeLockGuard, WakeLockManager};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ResourcePolicy {
    pub memory: MemoryPolicy,
    pub cpu: CpuPolicy,
}

impl ResourcePolicy {
    pub fn default_from_system() -> Self {
        Self {
            memory: MemoryPolicy::from_system(),
            cpu: CpuPolicy::from_system(false),
        }
    }

    pub fn with_low_priority(mut self, low_priority: bool) -> Self {
        self.cpu = CpuPolicy::new(self.cpu.total_threads, low_priority);
        self
    }

    pub fn with_ram_cap_bytes(mut self, cap_bytes: u64) -> Result<Self, String> {
        self.memory = self.memory.with_custom_cap(cap_bytes)?;
        Ok(self)
    }
}
