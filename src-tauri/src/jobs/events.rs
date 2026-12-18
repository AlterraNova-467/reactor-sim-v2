use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::path::Path;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EventType {
    StageStart,
    BatchUpdate,
    EntropyUpdate,
    Heartbeat,
    Warning,
    Checkpoint,
    Complete,
    Error,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct WorkerEvent {
    pub ts_utc: String,
    pub run_id: String,
    pub event_type: EventType,
    pub stage: String,
    pub progress_pct: f64,
    pub payload: Value,
}

impl WorkerEvent {
    pub fn is_terminal(&self) -> bool {
        matches!(self.event_type, EventType::Complete | EventType::Error)
    }
}

/// Strictly parse structured worker events from events.jsonl (never scrapes raw stdout or worker.log).
pub fn parse_event_line(line: &str) -> Result<WorkerEvent, String> {
    let event: WorkerEvent =
        serde_json::from_str(line).map_err(|e| format!("invalid events.jsonl record: {}", e))?;
    if !(0.0..=100.0).contains(&event.progress_pct) {
        return Err(format!(
            "progress_pct out of range [0, 100]: {}",
            event.progress_pct
        ));
    }
    Ok(event)
}

pub fn read_events_jsonl(path: &Path) -> Result<Vec<WorkerEvent>, String> {
    if !path.exists() {
        return Ok(Vec::new());
    }
    let content = std::fs::read_to_string(path)
        .map_err(|e| format!("failed to read events.jsonl: {}", e))?;
    let mut events = Vec::new();
    for (idx, line) in content.lines().enumerate() {
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let ev = parse_event_line(trimmed)
            .map_err(|e| format!("events.jsonl line {}: {}", idx + 1, e))?;
        events.push(ev);
    }
    Ok(events)
}
