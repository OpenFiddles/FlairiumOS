// Shared settings.conf reading for Flair Settings and the update notifier.
// Both binaries include! this file so there is one key reader and one
// quiet-hours parser. Std only, no crates.

fn settings_file() -> std::path::PathBuf {
    if let Ok(p) = std::env::var("FLARIUM_SETTINGS_FILE") {
        return std::path::PathBuf::from(p);
    }
    let home = std::env::var("HOME").unwrap_or_else(|_| "/tmp".into());
    std::path::PathBuf::from(home).join(".config/flarium/settings.conf")
}

fn read_key(path: &std::path::PathBuf, key: &str) -> Option<String> {
    let text = std::fs::read_to_string(path).ok()?;
    for line in text.lines() {
        let line = line.trim();
        if let Some(rest) = line.strip_prefix(&format!("{key}=")) {
            return Some(rest.trim().trim_matches('"').to_string());
        }
    }
    None
}

// Quiet hours: a recorded nudges-off window, e.g. 22:00-07:00 (wraps
// midnight). `--at HH:MM` answers whether a given local time falls inside
// (start inclusive, end exclusive) so scripts and the shell can ask
// without this tool guessing the timezone. Junk stored values read
// unknown/null and are never echoed; a zero-length window is refused
// (all day or no day would be a guess).
fn parse_hhmm(s: &str) -> Option<u16> {
    let b = s.as_bytes();
    if b.len() != 5 || b[2] != b':' { return None; }
    if !b.iter().enumerate().all(|(i, c)| i == 2 || c.is_ascii_digit()) { return None; }
    let h: u16 = s[..2].parse().ok()?;
    let m: u16 = s[3..].parse().ok()?;
    if h > 23 || m > 59 { return None; }
    Some(h * 60 + m)
}

fn fmt_hhmm(mins: u16) -> String { format!("{:02}:{:02}", mins / 60, mins % 60) }

// Some(None) = off, Some(Some((start, end))) = window, None = junk stored.
fn quiet_hours_read() -> Option<Option<(u16, u16)>> {
    match read_key(&settings_file(), "QUIET_HOURS").as_deref() {
        None => Some(None),
        Some("off") => Some(None),
        Some(v) => {
            let (a, b) = v.split_once('-')?;
            let (start, end) = (parse_hhmm(a)?, parse_hhmm(b)?);
            if start == end { return None; }
            Some(Some((start, end)))
        }
    }
}

fn quiet_hours_recorded() -> bool {
    read_key(&settings_file(), "QUIET_HOURS").is_some()
}

fn quiet_hours_label() -> Option<String> {
    match quiet_hours_read()? {
        None => Some("off".into()),
        Some((start, end)) => Some(format!("{}-{}", fmt_hhmm(start), fmt_hhmm(end))),
    }
}

fn quiet_active(start: u16, end: u16, at: u16) -> bool {
    if start < end { at >= start && at < end } else { at >= start || at < end }
}
