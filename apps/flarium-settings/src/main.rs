//! flarium-settings -- Flair Settings, the everyday FlairiumOS settings pages.
//! Std-only Rust backend: settings file + Plasma-facing tools, CLI and QML.
//!
//! Appearance changes are honest: exit 0 only after plasma-apply-colorscheme
//! succeeded and ~/.config/kdeglobals really names the new scheme. Night colour
//! writes kwinrc, asks KWin to reconfigure, and checks KWin's own NightLight
//! D-Bus properties when a KWin session is running. The window stays open while
//! an action runs, shows running/result/error text inside the window, and
//! re-reads the shown values after every action.
use std::env;
use std::fs;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::os::unix::fs::PermissionsExt;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::Duration;

const VERSION: &str = "0.2.0";
const APP: &str = "flarium-settings";
const PLUGIN: &str = "org.flarium.settings";

fn home_file(rel: &str) -> PathBuf {
    let home = env::var("HOME").unwrap_or_else(|_| "/tmp".into());
    PathBuf::from(home).join(rel)
}

fn kdeglobals_file() -> PathBuf {
    home_file(".config/kdeglobals")
}

fn kwinrc_file() -> PathBuf {
    home_file(".config/kwinrc")
}

fn kcminputrc_file() -> PathBuf {
    home_file(".config/kcminputrc")
}

const FONT_KEYS: [&str; 6] = ["font", "smallFont", "toolbarFont", "menuFont", "activeFont", "fixed"];
const RESTART_LINE: &str = "restart Plasma to see it everywhere";

fn setup_conf() -> PathBuf {
    PathBuf::from(env::var("FLARIUM_SETUP_CONF").unwrap_or_else(|_| "/etc/flarium/setup.conf".into()))
}

fn apply_tool() -> String {
    env::var("FLARIUM_SETTINGS_APPLY_TOOL")
        .ok()
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| "plasma-apply-colorscheme".into())
}

fn write_key(path: &PathBuf, key: &str, value: &str) -> std::io::Result<()> {
    if let Some(parent) = path.parent() { fs::create_dir_all(parent)?; }
    let text = fs::read_to_string(path).unwrap_or_default();
    let mut lines: Vec<String> = Vec::new();
    let mut replaced = false;
    for line in text.lines() {
        if line.starts_with(&format!("{key}=")) {
            lines.push(format!("{key}={value}"));
            replaced = true;
        } else {
            lines.push(line.to_string());
        }
    }
    if !replaced { lines.push(format!("{key}={value}")); }
    fs::write(path, lines.join("\n") + "\n")
}

// KConfig-style INI reader/writer: [Group] then Key=Value.
fn read_ini(path: &PathBuf, group: &str, key: &str) -> Option<String> {
    let text = fs::read_to_string(path).ok()?;
    let mut section = String::new();
    for line in text.lines() {
        let t = line.trim();
        if t.starts_with('[') && t.ends_with(']') {
            section = t[1..t.len() - 1].to_string();
        } else if section == group {
            if let Some(rest) = t.strip_prefix(&format!("{key}=")) {
                return Some(rest.trim().to_string());
            }
        }
    }
    None
}

fn set_ini(path: &PathBuf, group: &str, key: &str, value: &str) -> std::io::Result<()> {
    if let Some(parent) = path.parent() { fs::create_dir_all(parent)?; }
    let text = fs::read_to_string(path).unwrap_or_default();
    let mut lines: Vec<String> = text.lines().map(|l| l.to_string()).collect();
    let mut group_start: Option<usize> = None;
    let mut group_end = lines.len();
    for i in 0..lines.len() {
        let t = lines[i].trim();
        if t.starts_with('[') && t.ends_with(']') {
            let section = &t[1..t.len() - 1];
            if let Some(gs) = group_start {
                if i > gs { group_end = i; break; }
            }
            if section == group { group_start = Some(i); }
        }
    }
    if let Some(gs) = group_start {
        for line in lines.iter_mut().take(group_end).skip(gs + 1) {
            if line.trim().starts_with(&format!("{key}=")) {
                *line = format!("{key}={value}");
                return fs::write(path, lines.join("\n") + "\n");
            }
        }
        let mut at = group_end;
        while at > gs + 1 && lines[at - 1].trim().is_empty() { at -= 1; }
        lines.insert(at, format!("{key}={value}"));
    } else {
        if !lines.is_empty() && !lines.last().map(|l| l.trim().is_empty()).unwrap_or(false) {
            lines.push(String::new());
        }
        lines.push(format!("[{group}]"));
        lines.push(format!("{key}={value}"));
    }
    fs::write(path, lines.join("\n") + "\n")
}

fn kwriteconfig_bin() -> Option<&'static str> {
    let path = env::var_os("PATH")?;
    for name in ["kwriteconfig6", "kwriteconfig5"] {
        for dir in env::split_paths(&path) {
            let candidate = dir.join(name);
            if let Ok(meta) = fs::metadata(&candidate) {
                if meta.is_file() && meta.permissions().mode() & 0o111 != 0 {
                    return Some(name);
                }
            }
        }
    }
    None
}

fn write_ini_entry(path: &PathBuf, group: &str, key: &str, value: &str) -> Result<(), String> {
    if let Some(bin) = kwriteconfig_bin() {
        let file = path.file_name().and_then(|n| n.to_str()).unwrap_or("kdeglobals");
        let out = Command::new(bin)
            .args(["--file", file, "--group", group, "--key", key, "--notify", value])
            .output()
            .map_err(|e| format!("cannot run {bin}: {e}"))?;
        if !out.status.success() {
            return Err(format!(
                "{bin} {key}={value} failed (exit {}): {}",
                out.status.code().unwrap_or(1),
                tool_output(&out)
            ));
        }
        return Ok(());
    }
    set_ini(path, group, key, value)
        .map_err(|e| format!("cannot write {}: {e}", path.display()))
}

struct ApplyOutcome {
    applied: bool,
    file: String,
    written: Vec<(String, String)>,
    restart_needed: bool,
    message: String,
}

fn json_written(entries: &[(String, String)]) -> String {
    let parts: Vec<String> = entries.iter()
        .map(|(k, v)| format!("{}:{}", json_escape(k), json_escape(v)))
        .collect();
    format!("{{{}}}", parts.join(","))
}

fn json_apply_result(value_key: &str, value_num: u32, out: &ApplyOutcome, dry_run: bool) -> String {
    format!(
        "{{\"{value_key}\":{value_num},\"applied\":{},\"dry_run\":{},\"file\":{},\"written\":{},\"restart_needed\":{},\"message\":{}}}",
        out.applied,
        dry_run,
        json_escape(&out.file),
        json_written(&out.written),
        out.restart_needed,
        json_escape(&out.message)
    )
}

fn font_parts(value: &str) -> Option<(String, String, String)> {
    let mut parts = value.splitn(3, ',');
    let family = parts.next()?.to_string();
    let size = parts.next()?.to_string();
    let rest = parts.next().unwrap_or("").to_string();
    if family.is_empty() || size.is_empty() { return None; }
    Some((family, size, rest))
}

fn build_font_value(family: &str, size: &str, rest: &str) -> String {
    if rest.is_empty() { format!("{family},{size}") } else { format!("{family},{size},{rest}") }
}

fn format_size(value: f64) -> String {
    let rounded = (value * 100.0).round() / 100.0;
    if (rounded - rounded.round()).abs() < 0.0001 {
        format!("{}", rounded.round() as i64)
    } else {
        let mut s = format!("{rounded:.2}");
        while s.ends_with('0') { s.pop(); }
        if s.ends_with('.') { s.pop(); }
        s
    }
}

fn parse_text_base(raw: &str) -> Vec<(String, String)> {
    let mut out = Vec::new();
    for part in raw.split(';') {
        if let Some((key, value)) = part.split_once('=') {
            if FONT_KEYS.contains(&key)
                && value.parse::<f64>().map(|n| n.is_finite() && n > 0.0).unwrap_or(false)
            {
                out.push((key.to_string(), value.to_string()));
            }
        }
    }
    out
}

fn serialize_text_base(entries: &[(String, String)]) -> String {
    entries.iter().map(|(k, v)| format!("{k}={v}")).collect::<Vec<_>>().join(";")
}

fn current_font_entries() -> Vec<(String, String)> {
    FONT_KEYS.iter().filter_map(|key| {
        read_ini(&kdeglobals_file(), "General", key).map(|value| (key.to_string(), value))
    }).collect()
}

fn appearance_raw() -> Option<String> {
    read_key(&settings_file(), "APPEARANCE")
}

fn appearance() -> String {
    appearance_raw().unwrap_or_else(|| "ember".into())
}

fn expected_scheme(stored: &str) -> &'static str {
    if stored == "breeze" { "BreezeDark" } else { "Flarium" }
}

fn night_read() -> Option<String> {
    match read_ini(&kwinrc_file(), "NightColor", "Active") {
        Some(v) if v.eq_ignore_ascii_case("true") => Some("on".into()),
        Some(v) if v.eq_ignore_ascii_case("false") => Some("off".into()),
        _ => None,
    }
}

fn night() -> String {
    night_read().unwrap_or_else(|| "off".into())
}

fn battery_saver_read() -> Option<String> {
    match read_key(&settings_file(), "BATTERY_SAVER").as_deref() {
        Some("on") => Some("on".into()),
        Some("off") => Some("off".into()),
        _ => None,
    }
}

fn battery_saver() -> String {
    battery_saver_read().unwrap_or_else(|| "off".into())
}

fn motion_read() -> Option<String> {
    match read_key(&settings_file(), "MOTION").as_deref() {
        Some("full") => Some("full".into()),
        Some("reduced") => Some("reduced".into()),
        _ => None,
    }
}

fn motion_setting() -> String {
    motion_read().unwrap_or_else(|| "full".into())
}

fn nudges_read() -> Option<String> {
    match read_key(&settings_file(), "UPDATE_NUDGES").as_deref() {
        Some("on") => Some("on".into()),
        Some("quiet") => Some("quiet".into()),
        _ => None,
    }
}

fn nudges_setting() -> String {
    nudges_read().unwrap_or_else(|| "on".into())
}

// Text size step for little screens: 100 / 125 / 150 percent. The step
// scales the point sizes in ~/.config/kdeglobals [General] (family and the
// rest of each KDE field list kept exactly), remembers the original sizes
// once in TEXT_SIZE_BASE so 100 is a real restore, and reads the file back
// to prove each entry landed. Junk stored values read back as unknown and
// are never echoed.
fn text_size_read() -> Option<u32> {
    match read_key(&settings_file(), "TEXT_SIZE").as_deref() {
        Some("100") => Some(100),
        Some("125") => Some(125),
        Some("150") => Some(150),
        _ => None,
    }
}

fn text_size_recorded() -> bool {
    read_key(&settings_file(), "TEXT_SIZE").is_some()
}

fn set_text_size(value: &str, dry_run: bool) -> Result<ApplyOutcome, String> {
    let step: u32 = match value.trim_end_matches('%') {
        "100" => 100,
        "125" => 125,
        "150" => 150,
        _ => return Err("text-size needs 100, 125 or 150".into()),
    };
    let step_str = step.to_string();
    let file = kdeglobals_file();
    let current = current_font_entries();
    let stored_raw = read_key(&settings_file(), "TEXT_SIZE_BASE");
    let mut base = stored_raw.as_deref().map(parse_text_base).unwrap_or_default();
    for (key, value) in &current {
        if !base.iter().any(|(k, _)| k == key) {
            if let Some((_family, size, _rest)) = font_parts(value) {
                base.push((key.clone(), size));
            }
        }
    }
    let mut targets: Vec<(String, String)> = Vec::new();
    for (key, value) in &current {
        let Some((family, size, rest)) = font_parts(value) else {
            return Err(format!("kdeglobals General {key} is not a KDE font entry: '{value}'"));
        };
        let base_size = base.iter().find(|(k, _)| k == key)
            .map(|(_, s)| s.clone())
            .unwrap_or_else(|| size.clone());
        let new_size = if step == 100 {
            base_size.clone()
        } else {
            let base_num: f64 = base_size.parse()
                .map_err(|_| format!("stored base size for {key} is not a number: '{base_size}'"))?;
            format_size(base_num * (step as f64) / 100.0)
        };
        targets.push((key.clone(), build_font_value(&family, &new_size, &rest)));
    }
    if current.is_empty() {
        if dry_run {
            return Ok(ApplyOutcome {
                applied: false,
                file: file.display().to_string(),
                written: Vec::new(),
                restart_needed: false,
                message: format!("would set text size: {step}%; no font entries in {} to scale, so nothing would be written", file.display()),
            });
        }
        write_key(&settings_file(), "TEXT_SIZE", &step_str)
            .map_err(|e| format!("cannot save settings: {e}"))?;
        return Ok(ApplyOutcome {
            applied: false,
            file: file.display().to_string(),
            written: Vec::new(),
            restart_needed: false,
            message: format!("text size: {step}% (saved; no font entries in {} to scale, so nothing was applied)", file.display()),
        });
    }
    if dry_run {
        let planned: Vec<String> = targets.iter().map(|(k, v)| format!("{k}={v}")).collect();
        return Ok(ApplyOutcome {
            applied: false,
            file: file.display().to_string(),
            written: targets,
            restart_needed: false,
            message: format!("would set text size: {step}% in {}: {}", file.display(), planned.join("; ")),
        });
    }
    let base_str = serialize_text_base(&base);
    if stored_raw.as_deref() != Some(base_str.as_str()) {
        write_key(&settings_file(), "TEXT_SIZE_BASE", &base_str)
            .map_err(|e| format!("cannot save text-size base: {e}"))?;
    }
    for (key, target) in &targets {
        write_ini_entry(&file, "General", key, target)
            .map_err(|e| format!("kdeglobals General {key} did not change: {e}"))?;
    }
    for (key, target) in &targets {
        let got = read_ini(&file, "General", key).unwrap_or_default();
        if got != *target {
            return Err(format!(
                "kdeglobals General {key} did not change: reads '{}' instead of '{}'",
                if got.is_empty() { "missing" } else { &got },
                target
            ));
        }
    }
    write_key(&settings_file(), "TEXT_SIZE", &step_str)
        .map_err(|e| format!("font sizes applied to kdeglobals, but settings.conf could not be written: {e}"))?;
    Ok(ApplyOutcome {
        applied: true,
        file: file.display().to_string(),
        written: targets,
        restart_needed: true,
        message: format!("text size: {step}% applied to {}; saved and applied to the settings files; {RESTART_LINE}", file.display()),
    })
}

fn cmd_text_size(json: bool) -> i32 {
    match text_size_read() {
        Some(n) => {
            if json { println!("{{\"text_size\":{n}}}"); }
            else { println!("text size: {n}%"); }
        }
        None if text_size_recorded() => {
            if json { println!("{{\"text_size\":null}}"); }
            else { println!("text size: unknown (recorded value is not 100, 125 or 150)"); }
        }
        None => {
            if json { println!("{{\"text_size\":100}}"); }
            else { println!("text size: 100% (default)"); }
        }
    }
    0
}

// Cursor size step for TV distance and little screens: 24 / 32 / 48 px.
// Writes [Mouse] cursorSize in ~/.config/kcminputrc and reads it back to
// prove it landed. 24 is the default: when no step was ever applied it
// writes nothing and says so. Junk stored values read back as unknown and
// are never echoed.
fn cursor_size_read() -> Option<u32> {
    match read_key(&settings_file(), "CURSOR_SIZE").as_deref() {
        Some("24") => Some(24),
        Some("32") => Some(32),
        Some("48") => Some(48),
        _ => None,
    }
}

fn cursor_size_recorded() -> bool {
    read_key(&settings_file(), "CURSOR_SIZE").is_some()
}

fn set_cursor_size(value: &str, dry_run: bool) -> Result<ApplyOutcome, String> {
    let step: u32 = match value.trim_end_matches("px") {
        "24" => 24,
        "32" => 32,
        "48" => 48,
        _ => return Err("cursor-size needs 24, 32 or 48".into()),
    };
    let step_str = step.to_string();
    let file = kcminputrc_file();
    if step == 24 && !cursor_size_recorded() {
        let message = if dry_run {
            "would set cursor size: 24px is the default; nothing would be written".to_string()
        } else {
            "cursor size: 24px (default; no step was applied, so nothing was written)".to_string()
        };
        return Ok(ApplyOutcome {
            applied: false,
            file: file.display().to_string(),
            written: Vec::new(),
            restart_needed: false,
            message,
        });
    }
    let targets = vec![("cursorSize".to_string(), step_str.clone())];
    if dry_run {
        return Ok(ApplyOutcome {
            applied: false,
            file: file.display().to_string(),
            written: targets,
            restart_needed: false,
            message: format!("would write [Mouse] cursorSize={step} in {}", file.display()),
        });
    }
    write_ini_entry(&file, "Mouse", "cursorSize", &step_str)
        .map_err(|e| format!("kcminputrc Mouse cursorSize did not change: {e}"))?;
    let got = read_ini(&file, "Mouse", "cursorSize").unwrap_or_default();
    if got != step_str {
        return Err(format!(
            "kcminputrc Mouse cursorSize did not change: reads '{}' instead of '{step}'",
            if got.is_empty() { "missing" } else { &got }
        ));
    }
    write_key(&settings_file(), "CURSOR_SIZE", &step_str)
        .map_err(|e| format!("cursor size applied to kcminputrc, but settings.conf could not be written: {e}"))?;
    Ok(ApplyOutcome {
        applied: true,
        file: file.display().to_string(),
        written: targets,
        restart_needed: true,
        message: format!("cursor size: {step}px applied to {}; saved and applied to the settings files; {RESTART_LINE}", file.display()),
    })
}

fn cmd_cursor_size(json: bool) -> i32 {
    match cursor_size_read() {
        Some(n) => {
            if json { println!("{{\"cursor_size\":{n}}}"); }
            else { println!("cursor size: {n}px"); }
        }
        None if cursor_size_recorded() => {
            if json { println!("{{\"cursor_size\":null}}"); }
            else { println!("cursor size: unknown (recorded value is not 24, 32 or 48)"); }
        }
        None => {
            if json { println!("{{\"cursor_size\":24}}"); }
            else { println!("cursor size: 24px (default)"); }
        }
    }
    0
}

// Clock format: 24-hour [General] TimeFormat=%H:%M or 12-hour
// [General] TimeFormat=%I:%M %p in ~/.config/kdeglobals. Reads the file back
// to prove the value landed; other keys and sections are kept intact.
fn clock_read() -> Option<u32> {
    match read_ini(&kdeglobals_file(), "General", "TimeFormat").as_deref() {
        Some("%H:%M") => Some(24),
        Some("%I:%M %p") => Some(12),
        _ => None,
    }
}

fn clock_recorded() -> bool {
    read_ini(&kdeglobals_file(), "General", "TimeFormat").is_some()
}

fn clock_format(step: u32) -> &'static str {
    if step == 12 { "%I:%M %p" } else { "%H:%M" }
}

fn set_clock(value: &str, dry_run: bool) -> Result<ApplyOutcome, String> {
    let step: u32 = match value {
        "12" => 12,
        "24" => 24,
        _ => return Err("clock needs 12 or 24".into()),
    };
    let format = clock_format(step);
    let file = kdeglobals_file();
    let targets = vec![("TimeFormat".to_string(), format.to_string())];
    if dry_run {
        return Ok(ApplyOutcome {
            applied: false,
            file: file.display().to_string(),
            written: targets,
            restart_needed: false,
            message: format!("would set clock: {step}-hour in {}: [General] TimeFormat={format}", file.display()),
        });
    }
    write_ini_entry(&file, "General", "TimeFormat", format)
        .map_err(|e| format!("kdeglobals General TimeFormat did not change: {e}"))?;
    let got = read_ini(&file, "General", "TimeFormat").unwrap_or_default();
    if got != format {
        return Err(format!(
            "kdeglobals General TimeFormat did not change: reads '{}' instead of '{format}'",
            if got.is_empty() { "missing" } else { &got }
        ));
    }
    Ok(ApplyOutcome {
        applied: true,
        file: file.display().to_string(),
        written: targets,
        restart_needed: true,
        message: format!("clock: {step}-hour applied to {} (General TimeFormat={format}); {RESTART_LINE}", file.display()),
    })
}

fn cmd_clock(json: bool) -> i32 {
    match clock_read() {
        Some(n) => {
            if json { println!("{{\"clock\":{n}}}"); }
            else { println!("clock: {n}-hour"); }
        }
        None if clock_recorded() => {
            if json { println!("{{\"clock\":null}}"); }
            else { println!("clock: unknown (TimeFormat is not a 12-hour or 24-hour format)"); }
        }
        None => {
            if json { println!("{{\"clock\":24}}"); }
            else { println!("clock: 24-hour (default)"); }
        }
    }
    0
}

// Charge limit for battery longevity: 80 / 100 percent. The preference is
// recorded as CHARGE_LIMIT in settings.conf. It is only "applied" when a
// battery actually exposes charge_control_end_threshold in sysfs and the
// value reads back after writing; hardware without that knob (most
// desktops, many laptops) gets saved-only honesty, never a fake applied.
// Sysfs thresholds can reset on reboot, so the saved preference is the
// owner's standing word and the message says so.
fn power_supply_dir() -> PathBuf {
    if let Ok(p) = env::var("FLARIUM_POWER_SUPPLY_DIR") { return PathBuf::from(p); }
    PathBuf::from("/sys/class/power_supply")
}

fn charge_threshold_files() -> Vec<PathBuf> {
    let mut out = Vec::new();
    if let Ok(entries) = fs::read_dir(power_supply_dir()) {
        let mut dirs: Vec<PathBuf> = entries.flatten().map(|e| e.path()).collect();
        dirs.sort();
        for dir in dirs {
            let is_battery = fs::read_to_string(dir.join("type"))
                .map(|t| t.trim() == "Battery").unwrap_or(false);
            let file = dir.join("charge_control_end_threshold");
            if is_battery && file.is_file() { out.push(file); }
        }
    }
    out
}

fn charge_hardware_values() -> Vec<u32> {
    charge_threshold_files().iter()
        .filter_map(|f| fs::read_to_string(f).ok())
        .filter_map(|v| v.trim().parse::<u32>().ok())
        .filter(|n| (1..=100).contains(n))
        .collect()
}

fn charge_limit_read() -> Option<u32> {
    match read_key(&settings_file(), "CHARGE_LIMIT").as_deref() {
        Some("80") => Some(80),
        Some("100") => Some(100),
        _ => None,
    }
}

fn charge_limit_recorded() -> bool {
    read_key(&settings_file(), "CHARGE_LIMIT").is_some()
}

fn set_charge_limit(value: &str, dry_run: bool) -> Result<ApplyOutcome, String> {
    let step: u32 = match value.strip_suffix('%').unwrap_or(value) {
        "80" => 80,
        "100" => 100,
        _ => return Err("charge-limit needs 80 or 100".into()),
    };
    let step_str = step.to_string();
    let files = charge_threshold_files();
    if files.is_empty() {
        if dry_run {
            return Ok(ApplyOutcome {
                applied: false,
                file: settings_file().display().to_string(),
                written: vec![("CHARGE_LIMIT".into(), step_str)],
                restart_needed: false,
                message: format!("would save charge limit: {step}%; this hardware exposes no charge threshold, so nothing would be applied"),
            });
        }
        write_key(&settings_file(), "CHARGE_LIMIT", &step_str)
            .map_err(|e| format!("cannot save settings: {e}"))?;
        return Ok(ApplyOutcome {
            applied: false,
            file: settings_file().display().to_string(),
            written: vec![("CHARGE_LIMIT".into(), step_str)],
            restart_needed: false,
            message: format!("charge limit: {step}% (saved; this hardware exposes no charge threshold, so nothing was applied)"),
        });
    }
    let written: Vec<(String, String)> = files.iter().map(|f| {
        let name = f.parent().and_then(|p| p.file_name())
            .and_then(|n| n.to_str()).unwrap_or("battery").to_string();
        (name, step_str.clone())
    }).collect();
    if dry_run {
        let names: Vec<String> = files.iter().map(|f| f.display().to_string()).collect();
        return Ok(ApplyOutcome {
            applied: false,
            file: names.join(", "),
            written,
            restart_needed: false,
            message: format!("would set charge limit: {step}% in {}", names.join(", ")),
        });
    }
    for file in &files {
        fs::write(file, format!("{step}\n"))
            .map_err(|e| format!("{} did not change: {e} (preference not recorded)", file.display()))?;
        let got = fs::read_to_string(file).unwrap_or_default();
        if got.trim() != step_str {
            return Err(format!(
                "{} did not change: reads '{}' instead of '{step}' (preference not recorded)",
                file.display(), if got.trim().is_empty() { "missing" } else { got.trim() }
            ));
        }
    }
    write_key(&settings_file(), "CHARGE_LIMIT", &step_str)
        .map_err(|e| format!("charge limit applied to hardware, but settings.conf could not be written: {e}"))?;
    Ok(ApplyOutcome {
        applied: true,
        file: files.iter().map(|f| f.display().to_string()).collect::<Vec<_>>().join(", "),
        written,
        restart_needed: false,
        message: format!("charge limit: {step}% applied to the battery threshold and saved; some firmware resets it on reboot, so the saved preference is your standing word"),
    })
}

fn cmd_charge_limit(json: bool) -> i32 {
    let hardware = charge_hardware_values();
    let supported = !charge_threshold_files().is_empty();
    if json {
        let limit = match charge_limit_read() {
            Some(n) => n.to_string(),
            None if charge_limit_recorded() => "null".into(),
            None => "100".into(),
        };
        let hw: Vec<String> = hardware.iter().map(|n| n.to_string()).collect();
        println!("{{\"charge_limit\":{limit},\"hardware\":[{}],\"supported\":{supported}}}", hw.join(","));
    } else {
        match charge_limit_read() {
            Some(n) => println!("charge limit: {n}%"),
            None if charge_limit_recorded() => println!("charge limit: unknown (recorded value is not 80 or 100)"),
            None => println!("charge limit: 100% (default)"),
        }
        if supported {
            let hw: Vec<String> = hardware.iter().map(|n| format!("{n}%")).collect();
            println!("hardware threshold: {}", if hw.is_empty() { "unreadable".into() } else { hw.join(", ") });
        } else {
            println!("hardware threshold: not exposed by this hardware");
        }
    }
    0
}

// USB power honesty: which USB devices the kernel is allowed to sleep.
// EmberKen compiles autosuspend in (no USB_AUTOSUSPEND switch exists in
// this kernel; only the default delay, 2s) and USB/HID are built in, so
// the live truth is per-device sysfs: power/control is "auto" (may
// sleep when idle) or "on" (always on). This command only reads --
// it changes nothing -- and says unknown plainly instead of guessing
// or echoing junk. Interfaces (names with ':') are not devices.
fn usb_devices_dir() -> PathBuf {
    if let Ok(p) = env::var("FLARIUM_USB_DEVICES_DIR") { return PathBuf::from(p); }
    PathBuf::from("/sys/bus/usb/devices")
}

struct UsbPower { id: String, name: String, control: Option<String>,
                  delay_ms: Option<i64>, status: Option<String> }

fn usb_power_rows() -> Option<Vec<UsbPower>> {
    let entries = fs::read_dir(usb_devices_dir()).ok()?;
    let mut dirs: Vec<PathBuf> = entries.flatten().map(|e| e.path()).collect();
    dirs.sort();
    let mut rows = Vec::new();
    for dir in dirs {
        let id = match dir.file_name().and_then(|n| n.to_str()) {
            Some(n) if !n.contains(':') => n.to_string(),
            _ => continue,
        };
        if !dir.join("idVendor").is_file() { continue; }
        let read = |f: &str| fs::read_to_string(dir.join(f)).ok()
            .map(|t| t.trim().to_string()).filter(|t| !t.is_empty());
        let name = read("product").unwrap_or_else(|| "unnamed USB device".into());
        let control = match read("power/control").as_deref() {
            Some("auto") => Some("auto".to_string()),
            Some("on") => Some("on".to_string()),
            _ => None,
        };
        let delay_ms = read("power/autosuspend_delay_ms")
            .and_then(|v| v.parse::<i64>().ok());
        let status = match read("power/runtime_status").as_deref() {
            Some(v @ ("active" | "suspended" | "suspending" | "resuming" | "error")) =>
                Some(v.to_string()),
            _ => None,
        };
        rows.push(UsbPower { id, name, control, delay_ms, status });
    }
    Some(rows)
}

fn usb_verdict(r: &UsbPower) -> String {
    match r.control.as_deref() {
        Some("auto") => match r.delay_ms {
            Some(ms) if ms >= 0 => format!("may sleep after {}s idle", ms as f64 / 1000.0),
            Some(_) => "allowed to sleep, but its idle delay is off, so it stays awake".into(),
            None => "may sleep when idle".into(),
        },
        Some("on") => "always on".into(),
        _ => "unknown (kernel exposes no power control)".into(),
    }
}

// The same rows as plain text for the Settings window USB Power page.
// Read-only like the CLI; capped so a hub full of devices cannot push
// the page off screen, with the hidden count named, never dropped.
fn usb_power_text() -> String {
    let rows = match usb_power_rows() {
        Some(r) => r,
        None => return "Cannot read USB devices, so Settings cannot tell which may sleep.".into(),
    };
    if rows.is_empty() { return "No USB devices found.".into(); }
    let may = rows.iter().filter(|r| r.control.as_deref() == Some("auto")).count();
    let always = rows.iter().filter(|r| r.control.as_deref() == Some("on")).count();
    let unknown = rows.len() - may - always;
    let mut out = format!("{} device(s) -- {may} may sleep when idle, {always} always on, {unknown} unknown",
                          rows.len());
    for r in rows.iter().take(12) {
        let now = r.status.as_deref().map(|v| format!(", now {v}")).unwrap_or_default();
        out.push_str(&format!("\n{} {} -- {}{now}", r.id, r.name, usb_verdict(r)));
    }
    if rows.len() > 12 {
        out.push_str(&format!("\n... and {} more (flarium-settings usb-power lists every one)",
                              rows.len() - 12));
    }
    out
}

fn cmd_usb_power(json: bool) -> i32 {
    let rows = match usb_power_rows() {
        Some(r) => r,
        None => {
            if json { println!("{{\"devices\":[],\"error\":\"cannot read USB devices\"}}"); }
            else { eprintln!("usb power: cannot read {} -- cannot tell which devices may sleep",
                             usb_devices_dir().display()); }
            return 1;
        }
    };
    let may = rows.iter().filter(|r| r.control.as_deref() == Some("auto")).count();
    let always = rows.iter().filter(|r| r.control.as_deref() == Some("on")).count();
    let unknown = rows.len() - may - always;
    if json {
        let devs: Vec<String> = rows.iter().map(|r| format!(
            "{{\"id\":{},\"name\":{},\"control\":{},\"may_sleep\":{},\"autosuspend_delay_ms\":{},\"runtime_status\":{}}}",
            json_escape(&r.id), json_escape(&r.name),
            r.control.as_deref().map(json_escape).unwrap_or_else(|| "null".into()),
            match r.control.as_deref() { Some("auto") => "true", Some("on") => "false", _ => "null" },
            r.delay_ms.map(|n| n.to_string()).unwrap_or_else(|| "null".into()),
            r.status.as_deref().map(json_escape).unwrap_or_else(|| "null".into()),
        )).collect();
        println!("{{\"devices\":[{}],\"may_sleep\":{may},\"always_on\":{always},\"unknown\":{unknown}}}",
                 devs.join(","));
    } else if rows.is_empty() {
        println!("usb power: no USB devices found");
    } else {
        println!("usb power: {} device(s) -- {may} may sleep when idle, {always} always on, {unknown} unknown",
                 rows.len());
        for r in &rows {
            let now = r.status.as_deref().map(|s| format!(", now {s}")).unwrap_or_default();
            println!("  {} {} -- {}{now}", r.id, r.name, usb_verdict(r));
        }
        println!("read-only: nothing was changed; a sleeping device wakes on use, and always-on is the safe choice for keyboards and storage you are using");
    }
    0
}


// Maker ports honesty: which /dev/ttyACM* and /dev/ttyUSB* serial
// ports exist right now, in plain words. EmberKen builds CDC-ACM and
// the common USB-serial bridges in (config.d/43-usb-serial-early), so
// a plugged-in board should appear here with no extra driver hunt.
// This command only lists the directory and reads metadata -- it
// never opens a port, because opening one can reset a board (DTR) --
// and it reports permission bits as bits, never claiming "you can
// use it" when it did not check who you are.
fn dev_dir() -> PathBuf {
    if let Ok(p) = env::var("FLARIUM_DEV_DIR") { return PathBuf::from(p); }
    PathBuf::from("/dev")
}

struct MakerPort { name: String, kind: &'static str, num: u64,
                   is_char: bool, mode: Option<u32> }

fn maker_ports() -> Option<Vec<MakerPort>> {
    use std::os::unix::fs::FileTypeExt;
    let entries = fs::read_dir(dev_dir()).ok()?;
    let mut rows = Vec::new();
    for e in entries.flatten() {
        let name = match e.file_name().into_string() { Ok(n) => n, Err(_) => continue };
        let (kind, rest) = if let Some(r) = name.strip_prefix("ttyACM") {
            ("acm", r)
        } else if let Some(r) = name.strip_prefix("ttyUSB") {
            ("usb-bridge", r)
        } else { continue };
        if rest.is_empty() || !rest.bytes().all(|b| b.is_ascii_digit()) { continue; }
        let num: u64 = rest.parse().unwrap_or(u64::MAX);
        // symlink_metadata: a symlink to a port is named as such by
        // is_char staying false, never followed into opening anything.
        let md = fs::symlink_metadata(e.path()).ok();
        let is_char = md.as_ref().map(|m| m.file_type().is_char_device()).unwrap_or(false);
        let mode = md.as_ref().map(|m| m.permissions().mode() & 0o777);
        rows.push(MakerPort { name, kind, num, is_char, mode });
    }
    rows.sort_by(|a, b| a.kind.cmp(b.kind).then(a.num.cmp(&b.num)).then(a.name.cmp(&b.name)));
    Some(rows)
}

fn port_access(mode: Option<u32>) -> String {
    let m = match mode { Some(m) => m, None => return "permissions unknown".into() };
    let who = |shift: u32, label: &str| -> Option<String> {
        let bits = (m >> shift) & 0o7;
        match bits {
            0 => None,
            0o6 | 0o7 => Some(format!("{label} can read/write")),
            0o4 | 0o5 => Some(format!("{label} can read")),
            0o2 | 0o3 => Some(format!("{label} can write")),
            _ => Some(format!("{label} has unusual access")),
        }
    };
    let parts: Vec<String> = [who(6, "owner"), who(3, "group"), who(0, "everyone else")]
        .into_iter().flatten().collect();
    if parts.is_empty() { "nobody has read/write access".into() } else { parts.join(", ") }
}

// The same rows as plain text for the Settings window Maker Ports
// page. Read-only like the CLI (never opens a port); capped so a hub
// full of boards cannot push the page off screen, hidden count named.
fn ports_text() -> String {
    let rows = match maker_ports() {
        Some(r) => r,
        None => return "Cannot read the device directory, so Settings cannot tell which maker ports exist.".into(),
    };
    if rows.is_empty() {
        return "No maker ports found -- plug in a board and it should appear as /dev/ttyACM0 or /dev/ttyUSB0 (EmberKen builds CDC-ACM and the common USB-serial bridges in, no extra driver hunt).".into();
    }
    let usable = rows.iter().filter(|r| r.is_char).count();
    let mut out = format!("{} found, {usable} usable", rows.len());
    for r in rows.iter().take(12) {
        let what = if r.kind == "acm" { "USB serial board (CDC-ACM)" }
                   else { "USB serial bridge (dongle/board)" };
        let state = if r.is_char { what } else { "not a character device -- not a usable port" };
        out.push_str(&format!("\n{} -- {state}; {}",
                              dev_dir().join(&r.name).display(), port_access(r.mode)));
    }
    if rows.len() > 12 {
        out.push_str(&format!("\n... and {} more (flarium-settings ports lists every one)",
                              rows.len() - 12));
    }
    out
}

fn cmd_ports(json: bool) -> i32 {
    let rows = match maker_ports() {
        Some(r) => r,
        None => {
            if json { println!("{{\"ports\":[],\"count\":0,\"usable\":0,\"opened\":false,\"error\":\"cannot read device directory\"}}"); }
            else { eprintln!("maker ports: cannot read {} -- cannot tell which ports exist", dev_dir().display()); }
            return 1;
        }
    };
    let usable = rows.iter().filter(|r| r.is_char).count();
    if json {
        let ports: Vec<String> = rows.iter().map(|r| format!(
            "{{\"path\":{},\"name\":{},\"kind\":{},\"character_device\":{},\"mode\":{},\"access\":{}}}",
            json_escape(&dev_dir().join(&r.name).display().to_string()),
            json_escape(&r.name), json_escape(r.kind), r.is_char,
            r.mode.map(|m| json_escape(&format!("{m:04o}"))).unwrap_or_else(|| "null".into()),
            json_escape(&port_access(r.mode)),
        )).collect();
        println!("{{\"ports\":[{}],\"count\":{},\"usable\":{usable},\"opened\":false}}",
                 ports.join(","), rows.len());
    } else if rows.is_empty() {
        println!("maker ports: none found -- plug in a board and it should appear as /dev/ttyACM0 or /dev/ttyUSB0 (EmberKen builds CDC-ACM and the common USB-serial bridges in, no extra driver hunt)");
    } else {
        println!("maker ports: {} found, {usable} usable", rows.len());
        for r in &rows {
            let what = if r.kind == "acm" { "USB serial board (CDC-ACM)" }
                       else { "USB serial bridge (dongle/board)" };
            let state = if r.is_char { what } else { "not a character device -- not a usable port" };
            println!("  {} -- {state}; {}", dev_dir().join(&r.name).display(), port_access(r.mode));
        }
        println!("read-only: nothing was opened (opening a port can reset a board); access above is the permission bits, not a promise your user is in the right group");
    }
    0
}

// Watchdog honesty: is there a hardware/software watchdog that can
// reset a hung machine, in plain words. EmberKen builds the common
// x86 watchdogs in (config.d/45-watchdog-early). This command NEVER
// opens /dev/watchdog -- opening it starts the countdown, and if
// nobody pets it the machine resets. It only lists the device
// directory (metadata) and reads the kernel's sysfs report
// (/sys/class/watchdog/watchdogN: identity/timeout/state/nowayout).
fn watchdog_sys_dir() -> PathBuf {
    if let Ok(p) = env::var("FLARIUM_WATCHDOG_DIR") { return PathBuf::from(p); }
    PathBuf::from("/sys/class/watchdog")
}

struct Watchdog { name: String, num: Option<u64>, is_char: bool,
                  identity: Option<String>, timeout: Option<u64>,
                  state: Option<String>, nowayout: Option<bool> }

fn wd_clean_identity(raw: Option<String>) -> Option<String> {
    let t = raw?.trim().to_string();
    if t.is_empty() || t.len() > 64 { return None; }
    if t.chars().all(|c| c.is_ascii_alphanumeric() || " -_./+()".contains(c)) {
        Some(t)
    } else { None }
}

fn wd_sys_field(dir: &std::path::Path, file: &str) -> Option<String> {
    fs::read_to_string(dir.join(file)).ok().map(|v| v.trim().to_string())
}

fn watchdogs() -> Option<Vec<Watchdog>> {
    use std::os::unix::fs::FileTypeExt;
    let entries = fs::read_dir(dev_dir()).ok()?;
    let mut rows = Vec::new();
    for e in entries.flatten() {
        let name = match e.file_name().into_string() { Ok(n) => n, Err(_) => continue };
        let num = if name == "watchdog" { None }
            else if let Some(rest) = name.strip_prefix("watchdog") {
                if rest.is_empty() || !rest.bytes().all(|b| b.is_ascii_digit()) { continue; }
                match rest.parse::<u64>() { Ok(n) => Some(n), Err(_) => continue }
            } else { continue };
        let md = fs::symlink_metadata(e.path()).ok();
        let is_char = md.as_ref().map(|m| m.file_type().is_char_device()).unwrap_or(false);
        // /dev/watchdog is the kernel's alias for watchdog0.
        let sys = watchdog_sys_dir().join(format!("watchdog{}", num.unwrap_or(0)));
        let identity = wd_clean_identity(wd_sys_field(&sys, "identity"));
        let timeout = wd_sys_field(&sys, "timeout")
            .and_then(|v| v.parse::<u64>().ok()).filter(|v| *v > 0 && *v <= 86400);
        let state = wd_sys_field(&sys, "state")
            .filter(|v| v == "active" || v == "inactive");
        let nowayout = wd_sys_field(&sys, "nowayout")
            .and_then(|v| match v.as_str() { "1" => Some(true), "0" => Some(false), _ => None });
        rows.push(Watchdog { name, num, is_char, identity, timeout, state, nowayout });
    }
    rows.sort_by(|a, b| a.num.cmp(&b.num).then(a.name.cmp(&b.name)));
    Some(rows)
}

fn cmd_watchdog(json: bool) -> i32 {
    let rows = match watchdogs() {
        Some(r) => r,
        None => {
            if json { println!("{{\"watchdogs\":[],\"count\":0,\"usable\":0,\"opened\":false,\"error\":\"cannot read device directory\"}}"); }
            else { eprintln!("watchdog: cannot read {} -- cannot tell whether a watchdog exists", dev_dir().display()); }
            return 1;
        }
    };
    let usable = rows.iter().filter(|r| r.is_char).count();
    if json {
        let items: Vec<String> = rows.iter().map(|r| format!(
            "{{\"path\":{},\"name\":{},\"character_device\":{},\"identity\":{},\"timeout_seconds\":{},\"state\":{},\"nowayout\":{}}}",
            json_escape(&dev_dir().join(&r.name).display().to_string()),
            json_escape(&r.name), r.is_char,
            r.identity.as_ref().map(|v| json_escape(v)).unwrap_or_else(|| "null".into()),
            r.timeout.map(|v| v.to_string()).unwrap_or_else(|| "null".into()),
            r.state.as_ref().map(|v| json_escape(v)).unwrap_or_else(|| "null".into()),
            r.nowayout.map(|v| v.to_string()).unwrap_or_else(|| "null".into()),
        )).collect();
        println!("{{\"watchdogs\":[{}],\"count\":{},\"usable\":{usable},\"opened\":false}}",
                 items.join(","), rows.len());
    } else if rows.is_empty() {
        println!("watchdog: none found -- no /dev/watchdog, so nothing can reset this machine if it hangs (EmberKen builds the common x86 watchdogs in; no device here means the hardware/firmware offers none)");
    } else {
        println!("watchdog: {} found, {usable} usable", rows.len());
        for r in &rows {
            if !r.is_char {
                println!("  {} -- not a character device -- not a usable watchdog", dev_dir().join(&r.name).display());
                continue;
            }
            let who = r.identity.as_deref().unwrap_or("identity unknown");
            let secs = r.timeout.map(|v| format!("resets after {v}s unpetted"))
                .unwrap_or_else(|| "timeout unknown".into());
            let state = match r.state.as_deref() {
                Some("active") => "currently counting",
                Some("inactive") => "not counting right now",
                _ => "state unknown",
            };
            let way = match r.nowayout {
                Some(true) => "once started it cannot be stopped (nowayout)",
                Some(false) => "can be disarmed by its owner (no nowayout)",
                None => "nowayout unknown",
            };
            println!("  {} -- {who}; {secs}; {state}; {way}", dev_dir().join(&r.name).display());
        }
        println!("read-only: nothing was opened (opening a watchdog starts its countdown); a watchdog only helps if something pets it while the system is healthy");
    }
    0
}

// TPM honesty: is there a trusted-platform chip the installer could
// offer to seal a disk-encryption key to, in plain words. EmberKen
// builds TIS/CRB in (config.d/46-tpm-early). This command NEVER opens
// /dev/tpm0 or /dev/tpmrm0 and sends no TPM commands -- it only lists
// the device directory (metadata) and reads the kernel's sysfs
// version report (/sys/class/tpm/tpmN/tpm_version_major). Presence
// is not a promise: the chip may be disabled in firmware, unowned,
// or unusable for sealing, and a passphrase/recovery path must
// always be left for the owner.
fn tpm_sys_dir() -> PathBuf {
    if let Ok(p) = env::var("FLARIUM_TPM_DIR") { return PathBuf::from(p); }
    PathBuf::from("/sys/class/tpm")
}

struct Tpm { name: String, num: u64, resource_manager: bool,
             is_char: bool, version_major: Option<u64> }

fn tpms() -> Option<Vec<Tpm>> {
    use std::os::unix::fs::FileTypeExt;
    let entries = fs::read_dir(dev_dir()).ok()?;
    let mut rows = Vec::new();
    for e in entries.flatten() {
        let name = match e.file_name().into_string() { Ok(n) => n, Err(_) => continue };
        let (rest, resource_manager) = if let Some(r) = name.strip_prefix("tpmrm") {
            (r, true)
        } else if let Some(r) = name.strip_prefix("tpm") {
            (r, false)
        } else { continue };
        if rest.is_empty() || !rest.bytes().all(|b| b.is_ascii_digit()) { continue; }
        let num = match rest.parse::<u64>() { Ok(n) => n, Err(_) => continue };
        let md = fs::symlink_metadata(e.path()).ok();
        let is_char = md.as_ref().map(|m| m.file_type().is_char_device()).unwrap_or(false);
        // /dev/tpmrmN is the resource-manager door to the same tpmN.
        let sys = tpm_sys_dir().join(format!("tpm{num}"));
        let version_major = wd_sys_field(&sys, "tpm_version_major")
            .and_then(|v| v.parse::<u64>().ok()).filter(|v| *v == 1 || *v == 2);
        rows.push(Tpm { name, num, resource_manager, is_char, version_major });
    }
    rows.sort_by(|a, b| a.num.cmp(&b.num)
        .then(a.resource_manager.cmp(&b.resource_manager)).then(a.name.cmp(&b.name)));
    Some(rows)
}

fn cmd_tpm(json: bool) -> i32 {
    let rows = match tpms() {
        Some(r) => r,
        None => {
            if json { println!("{{\"tpms\":[],\"count\":0,\"usable\":0,\"opened\":false,\"error\":\"cannot read device directory\"}}"); }
            else { eprintln!("tpm: cannot read {} -- cannot tell whether a TPM exists", dev_dir().display()); }
            return 1;
        }
    };
    let usable = rows.iter().filter(|r| r.is_char).count();
    if json {
        let items: Vec<String> = rows.iter().map(|r| format!(
            "{{\"path\":{},\"name\":{},\"kind\":{},\"character_device\":{},\"version_major\":{}}}",
            json_escape(&dev_dir().join(&r.name).display().to_string()),
            json_escape(&r.name),
            json_escape(if r.resource_manager { "resource-manager" } else { "device" }),
            r.is_char,
            r.version_major.map(|v| v.to_string()).unwrap_or_else(|| "null".into()),
        )).collect();
        println!("{{\"tpms\":[{}],\"count\":{},\"usable\":{usable},\"opened\":false}}",
                 items.join(","), rows.len());
    } else if rows.is_empty() {
        println!("tpm: none found -- no /dev/tpm0, so disk encryption here would rely on a passphrase alone (EmberKen builds the common TPM drivers in; no device here means the hardware/firmware offers none or has it switched off)");
    } else {
        println!("tpm: {} found, {usable} usable", rows.len());
        for r in &rows {
            if !r.is_char {
                println!("  {} -- not a character device -- not a usable TPM", dev_dir().join(&r.name).display());
                continue;
            }
            let door = if r.resource_manager {
                "resource-manager door (the shared, safer way in)"
            } else { "direct device door" };
            let version = match r.version_major {
                Some(2) => "TPM 2.0".to_string(),
                Some(1) => "TPM 1.2-era".to_string(),
                _ => "version unknown".to_string(),
            };
            println!("  {} -- {version}; {door}", dev_dir().join(&r.name).display());
        }
        println!("read-only: nothing was opened and no TPM commands were sent; a TPM being present does not promise it is enabled, owned, or ready to seal a key, and a passphrase/recovery path must always be left for the owner");
    }
    0
}

include!("../../../rootfs-kde/flarium-settings-keys.rs");
include!("clock_part1.rs");
include!("clock_part2.rs");
