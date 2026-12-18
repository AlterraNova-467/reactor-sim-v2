use serde::{Deserialize, Serialize};
use std::collections::HashMap;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum CpuPriority {
    Normal,
    Low,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct CpuPolicy {
    pub total_threads: usize,
    pub low_priority: bool,
    pub effective_threads: usize,
    pub priority: CpuPriority,
}

impl CpuPolicy {
    /// Default uses all CPU threads at Normal priority; Low-Priority drops to 50% of threads at Low OS priority.
    pub fn new(total_threads: usize, low_priority: bool) -> Self {
        let total = total_threads.max(1);
        let (effective_threads, priority) = if low_priority {
            ((total / 2).max(1), CpuPriority::Low)
        } else {
            (total, CpuPriority::Normal)
        };
        Self {
            total_threads: total,
            low_priority,
            effective_threads,
            priority,
        }
    }

    pub fn from_system(low_priority: bool) -> Self {
        let detected = std::thread::available_parallelism()
            .map(|n| n.get())
            .unwrap_or(1);
        Self::new(detected, low_priority)
    }

    pub fn env_vars(&self) -> HashMap<String, String> {
        let threads = self.effective_threads.to_string();
        let mut env = HashMap::new();
        env.insert("OMP_NUM_THREADS".to_string(), threads.clone());
        env.insert("OPENMC_THREADS".to_string(), threads);
        env
    }

    pub fn worker_args(&self) -> Vec<String> {
        let mut args = vec![
            "--threads".to_string(),
            self.effective_threads.to_string(),
        ];
        if self.low_priority {
            args.push("--low-priority".to_string());
        }
        args
    }
}
