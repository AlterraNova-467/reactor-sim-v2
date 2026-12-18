use serde::{Deserialize, Serialize};

/// Default RAM reserved for the operating system and desktop shell (6 GiB).
pub const RESERVED_OS_RAM_BYTES: u64 = 6 * 1024 * 1024 * 1024;
/// Minimum configurable RAM cap floor (512 MiB).
pub const MIN_RAM_CAP_BYTES: u64 = 512 * 1024 * 1024;
/// Default fraction of RAM cap at which a warning event is emitted.
pub const DEFAULT_WARNING_RATIO: f64 = 0.90;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub struct MemorySnapshot {
    pub total_bytes: u64,
    pub available_bytes: u64,
    pub used_bytes: u64,
}

impl MemorySnapshot {
    pub fn new(total_bytes: u64, available_bytes: u64) -> Self {
        let clamped_avail = available_bytes.min(total_bytes);
        let used_bytes = total_bytes.saturating_sub(clamped_avail);
        Self {
            total_bytes,
            available_bytes: clamped_avail,
            used_bytes,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct MemoryPolicy {
    pub total_ram_bytes: u64,
    pub reserved_os_bytes: u64,
    pub cap_bytes: u64,
    pub warning_ratio: f64,
}

impl MemoryPolicy {
    /// Default RAM cap is detected system RAM minus 6 GiB (floored at MIN_RAM_CAP_BYTES).
    pub fn default_for_total(total_ram_bytes: u64) -> Self {
        let default_cap = total_ram_bytes
            .saturating_sub(RESERVED_OS_RAM_BYTES)
            .max(MIN_RAM_CAP_BYTES.min(total_ram_bytes));
        Self {
            total_ram_bytes,
            reserved_os_bytes: RESERVED_OS_RAM_BYTES,
            cap_bytes: default_cap,
            warning_ratio: DEFAULT_WARNING_RATIO,
        }
    }

    pub fn from_system() -> Self {
        match detect_system_memory() {
            Ok(snap) => Self::default_for_total(snap.total_bytes),
            Err(_) => {
                // Conservative 16 GiB assumption only if OS query fails.
                Self::default_for_total(16 * 1024 * 1024 * 1024)
            }
        }
    }

    pub fn with_custom_cap(mut self, cap_bytes: u64) -> Result<Self, String> {
        if cap_bytes < MIN_RAM_CAP_BYTES {
            return Err(format!(
                "RAM cap {} bytes is below minimum allowed {} bytes",
                cap_bytes, MIN_RAM_CAP_BYTES
            ));
        }
        if self.total_ram_bytes > 0 && cap_bytes > self.total_ram_bytes {
            return Err(format!(
                "RAM cap {} bytes exceeds detected system RAM {} bytes",
                cap_bytes, self.total_ram_bytes
            ));
        }
        self.cap_bytes = cap_bytes;
        Ok(self)
    }

    pub fn with_warning_ratio(mut self, ratio: f64) -> Result<Self, String> {
        if !(0.5..=1.0).contains(&ratio) {
            return Err(format!(
                "warning_ratio {} must be within [0.5, 1.0]",
                ratio
            ));
        }
        self.warning_ratio = ratio;
        Ok(self)
    }

    pub fn warning_threshold_bytes(&self) -> u64 {
        ((self.cap_bytes as f64) * self.warning_ratio).round() as u64
    }

    pub fn is_warning(&self, used_bytes: u64) -> bool {
        used_bytes >= self.warning_threshold_bytes() && used_bytes <= self.cap_bytes
    }

    pub fn exceeds_cap(&self, used_bytes: u64) -> bool {
        used_bytes > self.cap_bytes
    }
}

#[cfg(target_os = "windows")]
pub fn detect_system_memory() -> Result<MemorySnapshot, String> {
    #[repr(C)]
    struct MemoryStatusEx {
        dw_length: u32,
        dw_memory_load: u32,
        ull_total_phys: u64,
        ull_avail_phys: u64,
        ull_total_page_file: u64,
        ull_avail_page_file: u64,
        ull_total_virtual: u64,
        ull_avail_virtual: u64,
        ull_avail_extended_virtual: u64,
    }

    extern "system" {
        fn GlobalMemoryStatusEx(lp_buffer: *mut MemoryStatusEx) -> i32;
    }

    let mut status = MemoryStatusEx {
        dw_length: std::mem::size_of::<MemoryStatusEx>() as u32,
        dw_memory_load: 0,
        ull_total_phys: 0,
        ull_avail_phys: 0,
        ull_total_page_file: 0,
        ull_avail_page_file: 0,
        ull_total_virtual: 0,
        ull_avail_virtual: 0,
        ull_avail_extended_virtual: 0,
    };

    let ok = unsafe { GlobalMemoryStatusEx(&mut status as *mut MemoryStatusEx) };
    if ok == 0 {
        return Err("GlobalMemoryStatusEx returned failure".to_string());
    }
    Ok(MemorySnapshot::new(
        status.ull_total_phys,
        status.ull_avail_phys,
    ))
}

#[cfg(not(target_os = "windows"))]
pub fn detect_system_memory() -> Result<MemorySnapshot, String> {
    let raw = std::fs::read_to_string("/proc/meminfo")
        .map_err(|e| format!("failed to read /proc/meminfo: {}", e))?;
    let mut total_kb: Option<u64> = None;
    let mut avail_kb: Option<u64> = None;
    for line in raw.lines() {
        if let Some(rest) = line.strip_prefix("MemTotal:") {
            total_kb = rest.split_whitespace().next().and_then(|v| v.parse().ok());
        } else if let Some(rest) = line.strip_prefix("MemAvailable:") {
            avail_kb = rest.split_whitespace().next().and_then(|v| v.parse().ok());
        }
    }
    let total = total_kb.ok_or_else(|| "MemTotal not found in /proc/meminfo".to_string())? * 1024;
    let avail = avail_kb.unwrap_or(0) * 1024;
    Ok(MemorySnapshot::new(total, avail))
}
