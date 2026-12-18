use std::path::Path;

/// Convert a Windows path (drive-letter path, optional \\?\ prefix) to a WSL /mnt/<drive>/... path.
/// Rejects UNC paths and relative paths without a drive letter.
pub fn windows_to_wsl(input: &str) -> Result<String, String> {
    let trimmed = input.trim();
    if trimmed.is_empty() {
        return Err("path is empty".to_string());
    }

    // Reject UNC paths (\\server\share or //server/share), except extended drive prefix \\?\X:
    if let Some(rest) = trimmed.strip_prefix(r"\\?\UNC\") {
        return Err(format!("UNC paths are not supported for WSL translation: \\\\{}", rest));
    }
    let normalized_prefix = trimmed.strip_prefix(r"\\?\").unwrap_or(trimmed);

    if normalized_prefix.starts_with(r"\\") || normalized_prefix.starts_with("//") {
        return Err(format!(
            "UNC paths are not supported for WSL translation: {}",
            trimmed
        ));
    }

    let bytes = normalized_prefix.as_bytes();
    if bytes.len() < 2 || bytes[1] != b':' || !bytes[0].is_ascii_alphabetic() {
        return Err(format!(
            "expected Windows drive-letter path (e.g. C:\\...), got: {}",
            trimmed
        ));
    }

    let drive = (bytes[0] as char).to_ascii_lowercase();
    let tail = &normalized_prefix[2..];
    if !tail.is_empty() && !tail.starts_with('\\') && !tail.starts_with('/') {
        return Err(format!(
            "drive-relative path is not supported (missing separator after drive letter): {}",
            trimmed
        ));
    }

    let segments: Vec<&str> = tail
        .split(['\\', '/'])
        .filter(|seg| !seg.is_empty())
        .collect();

    if segments.is_empty() {
        Ok(format!("/mnt/{}", drive))
    } else {
        Ok(format!("/mnt/{}/{}", drive, segments.join("/")))
    }
}

/// Convert a WSL /mnt/<drive>/... path back to a canonical Windows drive path (e.g. C:\...).
pub fn wsl_to_windows(input: &str) -> Result<String, String> {
    let trimmed = input.trim();
    if trimmed.is_empty() {
        return Err("WSL path is empty".to_string());
    }

    let rest = trimmed
        .strip_prefix("/mnt/")
        .ok_or_else(|| format!("WSL path must start with /mnt/<drive>: {}", trimmed))?;

    let mut parts = rest.split('/').filter(|s| !s.is_empty());
    let drive_seg = parts
        .next()
        .ok_or_else(|| format!("missing drive letter in WSL path: {}", trimmed))?;

    let drive_bytes = drive_seg.as_bytes();
    if drive_bytes.len() != 1 || !drive_bytes[0].is_ascii_alphabetic() {
        return Err(format!(
            "invalid drive letter '{}' in WSL path: {}",
            drive_seg, trimmed
        ));
    }

    let drive = (drive_bytes[0] as char).to_ascii_uppercase();
    let remainder: Vec<&str> = parts.collect();
    if remainder.is_empty() {
        Ok(format!("{}:\\", drive))
    } else {
        Ok(format!("{}:\\{}", drive, remainder.join("\\")))
    }
}

pub fn host_path_to_wsl(path: &Path) -> Result<String, String> {
    windows_to_wsl(&path.to_string_lossy())
}
