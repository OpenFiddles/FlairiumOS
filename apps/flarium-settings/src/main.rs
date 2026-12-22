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

fn settings_file() -> PathBuf {
    if let Ok(p) = env::var("FLARIUM_SETTINGS_FILE") { return PathBuf::from(p); }
    home_file(".config/flarium/settings.conf")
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

fn read_key(path: &PathBuf, key: &str) -> Option<String> {
    let text = fs::read_to_string(path).ok()?;
    for line in text.lines() {
        let line = line.trim();
        if let Some(rest) = line.strip_prefix(&format!("{key}=")) {
            return Some(rest.trim().trim_matches('"').to_string());
        }
    }
    None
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

// Battery-saver profile: one toggle. Turning it on calms motion and quiets
// update nudges, first remembering the owner's own choices; turning it off
// puts those exact choices back. Night colour is left alone on purpose --
// a tint is comfort, not a battery saving, and we don't claim otherwise.
// Turning it on twice never overwrites the remembered choices.
fn set_battery_saver(state: &str) -> Result<String, String> {
    let file = settings_file();
    match state {
        "on" | "true" | "1" => {
            if battery_saver() == "on" {
                return Ok("battery-saver: already on (motion reduced, update nudges quiet)".into());
            }
            write_key(&file, "BATTERY_SAVER_PREV_MOTION", &motion_setting())
                .map_err(|e| format!("cannot save settings: {e}"))?;
            write_key(&file, "BATTERY_SAVER_PREV_NUDGES", &nudges_setting())
                .map_err(|e| format!("cannot save settings: {e}"))?;
            write_key(&file, "MOTION", "reduced").map_err(|e| format!("cannot save settings: {e}"))?;
            write_key(&file, "UPDATE_NUDGES", "quiet").map_err(|e| format!("cannot save settings: {e}"))?;
            write_key(&file, "BATTERY_SAVER", "on").map_err(|e| format!("cannot save settings: {e}"))?;
            Ok("battery-saver: on (motion reduced, update nudges quiet; your old choices are remembered)".into())
        }
        "off" | "false" | "0" => {
            if battery_saver() != "on" {
                return Ok("battery-saver: already off".into());
            }
            let prev_motion = match read_key(&file, "BATTERY_SAVER_PREV_MOTION").as_deref() {
                Some("reduced") => "reduced",
                _ => "full",
            };
            let prev_nudges = match read_key(&file, "BATTERY_SAVER_PREV_NUDGES").as_deref() {
                Some("quiet") => "quiet",
                _ => "on",
            };
            write_key(&file, "MOTION", prev_motion).map_err(|e| format!("cannot save settings: {e}"))?;
            write_key(&file, "UPDATE_NUDGES", prev_nudges).map_err(|e| format!("cannot save settings: {e}"))?;
            write_key(&file, "BATTERY_SAVER", "off").map_err(|e| format!("cannot save settings: {e}"))?;
            Ok(format!("battery-saver: off (motion {prev_motion}, update nudges {prev_nudges} restored)"))
        }
        _ => Err("battery-saver needs on or off".into()),
    }
}

fn cmd_battery_saver(json: bool) -> i32 {
    if json {
        println!("{{\"battery_saver\":{},\"motion\":{},\"update_nudges\":{}}}",
            json_escape(&battery_saver()), json_escape(&motion_setting()),
            json_escape(&nudges_setting()));
    } else {
        println!("battery-saver: {}", battery_saver());
        println!("motion: {}", motion_setting());
        println!("update nudges: {}", nudges_setting());
    }
    0
}

// Direct owner control of the two choices battery-saver bundles. Until
// now MOTION / UPDATE_NUDGES could only change as a side effect of the
// battery-saver toggle. Setting one directly while battery-saver is on
// also updates the remembered choice, so turning battery-saver off later
// restores the owner's latest word, never a stale one.
fn set_motion(value: &str) -> Result<String, String> {
    let value = match value {
        "full" => "full",
        "reduced" => "reduced",
        _ => return Err("motion needs full or reduced".into()),
    };
    let file = settings_file();
    write_key(&file, "MOTION", value).map_err(|e| format!("cannot save settings: {e}"))?;
    if battery_saver() == "on" {
        write_key(&file, "BATTERY_SAVER_PREV_MOTION", value)
            .map_err(|e| format!("cannot save settings: {e}"))?;
        Ok(format!("motion: {value} (battery-saver is on; this is now the choice it restores)"))
    } else {
        Ok(format!("motion: {value}"))
    }
}

fn set_nudges(value: &str) -> Result<String, String> {
    let value = match value {
        "on" => "on",
        "quiet" => "quiet",
        _ => return Err("nudges needs on or quiet".into()),
    };
    let file = settings_file();
    write_key(&file, "UPDATE_NUDGES", value).map_err(|e| format!("cannot save settings: {e}"))?;
    if battery_saver() == "on" {
        write_key(&file, "BATTERY_SAVER_PREV_NUDGES", value)
            .map_err(|e| format!("cannot save settings: {e}"))?;
        Ok(format!("update nudges: {value} (battery-saver is on; this is now the choice it restores)"))
    } else {
        Ok(format!("update nudges: {value}"))
    }
}

fn cmd_motion(json: bool) -> i32 {
    if json {
        println!("{{\"motion\":{}}}", json_escape(&motion_setting()));
    } else {
        println!("motion: {}", motion_setting());
    }
    0
}

fn cmd_nudges(json: bool) -> i32 {
    if json {
        println!("{{\"update_nudges\":{}}}", json_escape(&nudges_setting()));
    } else {
        println!("update nudges: {}", nudges_setting());
    }
    0
}


// Appearance / night read-back. Every other toggle answers with no
// argument (and --json for scripts); these two used to error instead,
// so a script had to parse `show` or guess. Read-back is allow-listed:
// a junk stored value reads "unknown" and is never echoed, and the
// recorded appearance is shown beside the scheme kdeglobals actually
// names, with a mismatch said plainly instead of papered over.
fn appearance_setting() -> &'static str {
    match read_key(&settings_file(), "APPEARANCE").as_deref() {
        None => "ember",
        Some("ember") | Some("Ember") => "ember",
        Some("breeze") | Some("breeze-dark") | Some("Breeze") => "breeze",
        Some(_) => "unknown",
    }
}

fn colour_scheme_setting() -> &'static str {
    match read_ini(&kdeglobals_file(), "General", "ColorScheme").as_deref() {
        None => "missing",
        Some("Flarium") => "Flarium",
        Some("BreezeDark") => "BreezeDark",
        Some(_) => "unknown",
    }
}

fn cmd_appearance(json: bool) -> i32 {
    let appearance = appearance_setting();
    let scheme = colour_scheme_setting();
    let matches = appearance != "unknown" && scheme == expected_scheme(appearance);
    if json {
        println!("{{\"appearance\":{},\"colour_scheme\":{},\"matches\":{}}}",
            json_escape(appearance), json_escape(scheme), matches);
    } else {
        println!("appearance: {appearance}");
        println!("colour scheme: {scheme}");
        if !matches {
            println!("note: recorded appearance and colour scheme do not match yet");
        }
    }
    0
}

fn cmd_night(json: bool) -> i32 {
    let state = night();
    // Mode is only meaningful recorded; junk/missing stays null/unknown.
    let mode = match read_ini(&kwinrc_file(), "NightColor", "Mode").as_deref() {
        Some(v) if !v.is_empty() && v.chars().all(|c| c.is_ascii_digit()) => Some(v.to_string()),
        _ => None,
    };
    if json {
        let mode_json = mode.as_deref().map(json_escape).unwrap_or_else(|| "null".into());
        println!("{{\"night\":{},\"mode\":{}}}", json_escape(&state), mode_json);
    } else {
        println!("night: {state}");
        println!("mode: {}", mode.as_deref().unwrap_or("not recorded"));
    }
    0
}

fn kwin_running() -> bool {
    if let Ok(entries) = fs::read_dir("/proc") {
        for entry in entries.flatten() {
            let name = entry.file_name();
            let Some(pid) = name.to_str() else { continue; };
            if !pid.chars().all(|c| c.is_ascii_digit()) { continue; }
            if let Ok(comm) = fs::read_to_string(entry.path().join("comm")) {
                let comm = comm.trim();
                if comm == "kwin_x11" || comm == "kwin_wayland" {
                    return true;
                }
            }
        }
    }
    false
}

struct KWinNight {
    enabled: Option<bool>,
    running: Option<bool>,
    mode: Option<u32>,
    current: Option<u32>,
    target: Option<u32>,
    raw: String,
}

fn kwin_night_state() -> Result<KWinNight, String> {
    let out = Command::new("busctl")
        .args([
            "--user", "get-property", "org.kde.KWin", "/org/kde/KWin/NightLight",
            "org.kde.KWin.NightLight", "enabled", "running", "mode",
            "currentTemperature", "targetTemperature",
        ])
        .output()
        .map_err(|e| format!("cannot run busctl: {e}"))?;
    let raw = format!("{}{}", String::from_utf8_lossy(&out.stdout), String::from_utf8_lossy(&out.stderr));
    if !out.status.success() {
        return Err(format!("busctl get-property failed: {}", raw.trim()));
    }
    let mut state = KWinNight { enabled: None, running: None, mode: None, current: None, target: None, raw: raw.clone() };
    for line in raw.lines() {
        let mut parts = line.split_whitespace();
        let (Some(kind), Some(value)) = (parts.next(), parts.next()) else { continue; };
        match (kind, value) {
            ("b", "true") | ("b", "false") => {
                let v = value == "true";
                if state.enabled.is_none() { state.enabled = Some(v); }
                else if state.running.is_none() { state.running = Some(v); }
            }
            ("u", v) | ("i", v) | ("t", v) => {
                if let Ok(n) = v.parse::<u32>() {
                    if state.mode.is_none() { state.mode = Some(n); }
                    else if state.current.is_none() { state.current = Some(n); }
                    else if state.target.is_none() { state.target = Some(n); }
                }
            }
            _ => {}
        }
    }
    Ok(state)
}

fn kwin_reconfigure() {
    let _ = Command::new("busctl")
        .args(["--user", "call", "org.kde.KWin", "/KWin", "org.kde.KWin", "reconfigure"])
        .status();
}

// Write one NightColor key through KDE's own kwriteconfig6 with --notify.
// KWin's NightLight plugin listens through KConfigWatcher, which only wakes on
// the org.kde.kconfig.notify D-Bus signal that KConfig's Notify flag sends;
// writing kwinrc directly (or calling org.kde.KWin.reconfigure) does not make
// KWin re-read NightColor while it is running.
fn kwin_write(key: &str, value: &str) -> Result<(), String> {
    let out = Command::new("kwriteconfig6")
        .args(["--file", "kwinrc", "--group", "NightColor", "--key", key, "--notify", value])
        .output()
        .map_err(|e| format!("cannot run kwriteconfig6: {e}"))?;
    if !out.status.success() {
        return Err(format!(
            "kwriteconfig6 {key}={value} failed (exit {}): {}",
            out.status.code().unwrap_or(1),
            tool_output(&out)
        ));
    }
    Ok(())
}

fn tool_output(out: &std::process::Output) -> String {
    let mut text = format!("{}{}", String::from_utf8_lossy(&out.stdout), String::from_utf8_lossy(&out.stderr));
    text = text.trim().to_string();
    if text.len() > 400 { text.truncate(400); }
    text
}

fn set_appearance(value: &str) -> Result<String, String> {
    let scheme = match value {
        "ember" | "Ember" => "Flarium",
        "breeze" | "breeze-dark" | "Breeze" => "BreezeDark",
        _ => return Err("appearance must be ember or breeze".into()),
    };
    let stored = if scheme == "Flarium" { "ember" } else { "breeze" };
    let tool = apply_tool();
    let output = Command::new(&tool)
        .arg(scheme)
        .output()
        .map_err(|e| format!("cannot run {tool}: {e}; the Plasma colour scheme tool is missing, so the colour scheme was not changed"))?;
    if !output.status.success() {
        let code = output.status.code().unwrap_or(1);
        let detail = tool_output(&output);
        return Err(format!(
            "{tool} {scheme} failed with exit {code}{}; the colour scheme was not changed",
            if detail.is_empty() { String::new() } else { format!(": {detail}") }
        ));
    }
    let got = read_ini(&kdeglobals_file(), "General", "ColorScheme").unwrap_or_default();
    if got != scheme {
        return Err(format!(
            "{tool} {scheme} returned 0 but ~/.config/kdeglobals ColorScheme is '{}' instead of '{scheme}'; the colour scheme was not changed",
            if got.is_empty() { "missing" } else { &got }
        ));
    }
    write_key(&settings_file(), "APPEARANCE", stored)
        .map_err(|e| format!("colour scheme changed to {scheme}, but settings.conf could not be written: {e}"))?;
    Ok(format!("Colour scheme changed to {scheme}; saved appearance {stored}."))
}

fn set_night(state: &str) -> Result<String, String> {
    let on = match state {
        "on" | "true" | "1" => true,
        "off" | "false" | "0" => false,
        _ => return Err("night needs on or off".into()),
    };
    let kwinrc = kwinrc_file();
    let old_active = read_ini(&kwinrc, "NightColor", "Active");
    let old_mode = read_ini(&kwinrc, "NightColor", "Mode");
    kwin_write("Active", if on { "true" } else { "false" })
        .map_err(|e| format!("cannot write kwinrc NightColor Active: {e}"))?;
    if on {
        kwin_write("Mode", "3")
            .map_err(|e| format!("cannot write kwinrc NightColor Mode: {e}"))?;
    }
    let got = read_ini(&kwinrc, "NightColor", "Active").unwrap_or_default();
    if got != (if on { "true" } else { "false" }) {
        return Err(format!("kwinrc NightColor Active reads '{}' after writing", if got.is_empty() { "missing" } else { &got }));
    }
    if on && read_ini(&kwinrc, "NightColor", "Mode").as_deref() != Some("3") {
        return Err("kwinrc NightColor Mode does not read 3 after writing".into());
    }
    let revert = || {
        if let Some(v) = &old_active { let _ = kwin_write("Active", v); }
        if let Some(v) = &old_mode { let _ = kwin_write("Mode", v); }
    };
    if !kwin_running() {
        return Ok(format!(
            "Night colour {state}: kwinrc NightColor Active={} (written; KWin is not running in this session, so it applies at the next KWin start).",
            if on { "true" } else { "false" }
        ));
    }
    kwin_reconfigure();
    let mut last = String::from("no KWin NightLight reply");
    for _ in 0..24 {
        match kwin_night_state() {
            Ok(st) => {
                let ok = if on {
                    st.enabled == Some(true) && st.running == Some(true) && st.mode == Some(3)
                } else {
                    st.enabled == Some(false) && st.running == Some(false)
                };
                if ok {
                    return Ok(format!(
                        "Night colour {state}: kwinrc NightColor Active={} Mode={}; KWin reports enabled={} running={} mode={} targetTemperature={}K currentTemperature={}K.",
                        if on { "true" } else { "false" },
                        if on { "3" } else { "unchanged" },
                        st.enabled.map(|b| b.to_string()).unwrap_or_else(|| "?".into()),
                        st.running.map(|b| b.to_string()).unwrap_or_else(|| "?".into()),
                        st.mode.map(|n| n.to_string()).unwrap_or_else(|| "?".into()),
                        st.target.map(|n| n.to_string()).unwrap_or_else(|| "?".into()),
                        st.current.map(|n| n.to_string()).unwrap_or_else(|| "?".into()),
                    ));
                }
                last = format!(
                    "enabled={} running={} mode={} currentTemperature={}K targetTemperature={}K",
                    st.enabled.map(|b| b.to_string()).unwrap_or_else(|| "?".into()),
                    st.running.map(|b| b.to_string()).unwrap_or_else(|| "?".into()),
                    st.mode.map(|n| n.to_string()).unwrap_or_else(|| "?".into()),
                    st.current.map(|n| n.to_string()).unwrap_or_else(|| "?".into()),
                    st.target.map(|n| n.to_string()).unwrap_or_else(|| "?".into()),
                );
            }
            Err(e) => last = e,
        }
        thread::sleep(Duration::from_millis(250));
    }
    revert();
    Err(format!(
        "KWin did not take night colour {state} (KWin reports {last}); kwinrc was put back to Active={} Mode={}",
        old_active.unwrap_or_else(|| "unset".into()),
        old_mode.unwrap_or_else(|| "unset".into())
    ))
}

fn run_cmd(bin: &str, args: &[&str]) -> i32 {
    match Command::new(bin).args(args).status() {
        Ok(s) => s.code().unwrap_or(1),
        Err(e) => { eprintln!("flarium-settings: cannot run {bin}: {e}"); 1 }
    }
}

fn build_file() -> PathBuf {
    PathBuf::from(env::var("FLARIUM_BUILD_FILE").unwrap_or_else(|_| "/etc/flarium-build".into()))
}

fn about_text() -> String {
    let text = fs::read_to_string(build_file()).unwrap_or_default();
    let mut out = String::new();
    for key in ["NAME", "ID", "COMMIT", "BRANCH", "DATE", "BUILT", "ARCH"] {
        for line in text.lines() {
            if let Some(v) = line.strip_prefix(&format!("{key}=")) {
                out.push_str(&format!("{}: {}\n", key.to_lowercase(), v));
            }
        }
    }
    if out.is_empty() { out.push_str("FlairiumOS build information is not available.\n"); }
    out
}

// Paste-safe support card: only allow-listed, sanitised values. Never a
// username, hostname, home path, IP, serial or free-form config value, so
// it can be pasted into a help question as-is.
fn clean_value(raw: Option<String>) -> Option<String> {
    let v = raw?;
    let v = v.trim().trim_matches('"').trim();
    if v.is_empty() || v.len() > 64 { return None; }
    if v.chars().all(|c| c.is_ascii_alphanumeric() || " .+_-".contains(c)) {
        Some(v.to_string())
    } else {
        None
    }
}

fn one_of(raw: Option<String>, allowed: &[&str]) -> String {
    match clean_value(raw) {
        Some(v) if allowed.contains(&v.as_str()) => v,
        _ => "unknown".into(),
    }
}

fn text_size_support() -> String {
    match text_size_read() {
        Some(n) => format!("{n}"),
        None if text_size_recorded() => "unknown".into(),
        None => "100".into(),
    }
}

fn cursor_size_support() -> String {
    match cursor_size_read() {
        Some(n) => format!("{n}"),
        None if cursor_size_recorded() => "unknown".into(),
        None => "24".into(),
    }
}

fn support_card() -> Vec<(String, String)> {
    let build = build_file();
    let mut rows: Vec<(String, String)> = vec![
        ("os".into(), "FlairiumOS".into()),
        ("settings".into(), VERSION.into()),
        ("arch".into(), std::env::consts::ARCH.into()),
        ("kernel".into(), clean_value(fs::read_to_string("/proc/sys/kernel/osrelease").ok())
            .unwrap_or_else(|| "unknown".into())),
        ("profile".into(), one_of(read_key(&setup_conf(), "DESKTOP_PROFILE"),
            &["full", "light", "minimal"])),
        ("appearance".into(), one_of(Some(appearance()), &["ember", "breeze"])),
        ("night".into(), one_of(Some(night()), &["on", "off"])),
        ("battery-saver".into(), one_of(Some(battery_saver()), &["on", "off"])),
        ("text-size".into(), text_size_support()),
        ("cursor-size".into(), cursor_size_support()),
        ("size-note".into(), "text and cursor sizes apply to the settings files; restart Plasma to see them everywhere".into()),
    ];
    for (label, key) in [("build name", "NAME"), ("build id", "ID"),
        ("build commit", "COMMIT"), ("build date", "DATE")] {
        rows.push((label.into(), clean_value(read_key(&build, key))
            .unwrap_or_else(|| "not recorded".into())));
    }
    rows
}

fn cmd_support_card(json: bool) -> i32 {
    let rows = support_card();
    if json {
        let parts: Vec<String> = rows.iter()
            .map(|(k, v)| format!("{}:{}", json_escape(k), json_escape(v))).collect();
        println!("{{{}}}", parts.join(","));
    } else {
        println!("FlairiumOS support card (safe to paste: no names, paths or addresses)");
        for (k, v) in &rows { println!("{k}: {v}"); }
    }
    0
}

fn wallpaper_path() -> Option<PathBuf> {
    for p in [
        "/usr/share/wallpapers/Flarium/contents/images/flarium-wallpaper.svg",
        "/usr/local/share/wallpapers/Flarium/contents/images/flarium-wallpaper.svg",
    ] {
        let path = PathBuf::from(p);
        if path.is_file() { return Some(path); }
    }
    None
}

struct ShowRead {
    appearance: Option<String>,
    colour_scheme: Option<String>,
    night: Option<String>,
    battery_saver: Option<String>,
    motion: Option<String>,
    nudges: Option<String>,
    text_size: Option<String>,
    cursor_size: Option<String>,
    profile: Option<String>,
    kwin: Option<Result<KWinNight, String>>,
}

fn show_read() -> ShowRead {
    let kwin = if kwin_running() { Some(kwin_night_state()) } else { None };
    ShowRead {
        appearance: appearance_raw(),
        colour_scheme: read_ini(&kdeglobals_file(), "General", "ColorScheme"),
        night: night_read(),
        battery_saver: battery_saver_read(),
        motion: motion_read(),
        nudges: nudges_read(),
        text_size: text_size_read().map(|n| n.to_string()),
        cursor_size: cursor_size_read().map(|n| n.to_string()),
        profile: read_key(&setup_conf(), "DESKTOP_PROFILE"),
        kwin,
    }
}

fn show() {
    let read = show_read();
    let profile = read.profile.clone().unwrap_or_else(|| "full (default)".into());
    let scheme = read.colour_scheme.clone().unwrap_or_else(|| "missing".into());
    let appearance = read.appearance.clone().unwrap_or_else(|| "ember".into());
    let night = read.night.clone().unwrap_or_else(|| "off".into());
    let battery = read.battery_saver.clone().unwrap_or_else(|| "off".into());
    let motion = read.motion.clone().unwrap_or_else(|| "full".into());
    let nudges = read.nudges.clone().unwrap_or_else(|| "on".into());
    println!("Flair Settings {VERSION}");
    println!("appearance: {}", appearance);
    println!("colour scheme: {}", scheme);
    println!("night: {}", night);
    println!("battery-saver: {} (motion {}, update nudges {})", battery, motion, nudges);
    println!("text size: {}%", read.text_size.clone().unwrap_or_else(|| "100".into()));
    println!("cursor size: {}px", read.cursor_size.clone().unwrap_or_else(|| "24".into()));
    if let Some(kwin) = &read.kwin {
        match kwin {
            Ok(st) => println!(
                "kwin night colour: enabled={} running={} mode={} currentTemperature={}K",
                st.enabled.map(|b| b.to_string()).unwrap_or_else(|| "?".into()),
                st.running.map(|b| b.to_string()).unwrap_or_else(|| "?".into()),
                st.mode.map(|n| n.to_string()).unwrap_or_else(|| "?".into()),
                st.current.map(|n| n.to_string()).unwrap_or_else(|| "?".into())
            ),
            Err(e) => println!("kwin night colour: {}", e),
        }
    }
    println!("desktop profile: {}", profile);
    println!("wallpaper: {}", wallpaper_path().map(|p| p.display().to_string()).unwrap_or_else(|| "missing".into()));
    println!("updates: run `flarium-settings update`");
    print!("{}", about_text());
}

fn json_opt(value: &Option<String>) -> String {
    match value {
        Some(v) => json_escape(v),
        None => "null".into(),
    }
}

fn kwin_opt<T: ToString>(value: &Option<T>) -> String {
    match value {
        Some(v) => json_escape(&v.to_string()),
        None => "null".into(),
    }
}

fn show_json() -> i32 {
    let read = show_read();
    let mut fields = vec![
        format!("\"appearance\":{}", json_opt(&read.appearance)),
        format!("\"colorScheme\":{}", json_opt(&read.colour_scheme)),
        format!("\"night\":{}", json_opt(&read.night)),
        format!("\"batterySaver\":{}", json_opt(&read.battery_saver)),
        format!("\"motion\":{}", json_opt(&read.motion)),
        format!("\"nudges\":{}", json_opt(&read.nudges)),
        format!("\"textSize\":{}", json_opt(&read.text_size)),
        format!("\"cursorSize\":{}", json_opt(&read.cursor_size)),
        format!("\"profile\":{}", json_opt(&read.profile)),
    ];
    if let Some(kwin) = &read.kwin {
        let (enabled, running, mode, current) = match kwin {
            Ok(st) => (
                kwin_opt(&st.enabled),
                kwin_opt(&st.running),
                kwin_opt(&st.mode),
                match st.current {
                    Some(n) => json_escape(&format!("{n}K")),
                    None => "null".into(),
                },
            ),
            Err(_) => ("null".into(), "null".into(), "null".into(), "null".into()),
        };
        fields.push(format!(
            "\"kwinNight\":{{\"enabled\":{},\"running\":{},\"mode\":{},\"currentTemperature\":{}}}",
            enabled, running, mode, current
        ));
    }
    let line = format!("{{{}}}", fields.join(","));
    if writeln!(std::io::stdout(), "{line}").is_err() {
        return 1;
    }
    0
}

fn usage() {
    println!("flarium-settings {VERSION} -- Flair Settings\n\
usage: flarium-settings [--window]\n\
       flarium-settings show [--json]\n\
       flarium-settings appearance [ember|breeze] [--json]\n\
       flarium-settings night [on|off] [--json]\n\
       flarium-settings battery-saver [on|off] [--json]\n\
       flarium-settings motion [full|reduced] [--json]\n\
       flarium-settings nudges [on|quiet] [--json]\n\
       flarium-settings text-size [100|125|150] [--json] [--dry-run]\n\
       flarium-settings cursor-size [24|32|48] [--json] [--dry-run]\n\
       flarium-settings support-card [--json]\n\
       flarium-settings update\n\
       flarium-settings --version");
}

fn json_escape(s: &str) -> String {
    let mut out = String::from("\"");
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""), '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"), '\r' => out.push_str("\\r"), '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"'); out
}

fn json_field(raw: &str, key: &str) -> Option<String> {
    let needle = format!("\"{}\"", key);
    let mut rest = raw.find(&needle)? + needle.len();
    let b = raw.as_bytes();
    while rest < b.len() && (b[rest] == b' ' || b[rest] == b':' || b[rest] == b'\t') { rest += 1; }
    if rest >= b.len() || b[rest] != b'"' { return None; }
    rest += 1;
    let mut out = String::new();
    let mut chars = raw[rest..].chars();
    while let Some(c) = chars.next() {
        match c {
            '"' => return Some(out),
            '\\' => match chars.next()? {
                'n' => out.push('\n'), 'r' => out.push('\r'), 't' => out.push('\t'),
                '"' => out.push('"'), '\\' => out.push('\\'), '/' => out.push('/'),
                other => out.push(other),
            },
            c => out.push(c),
        }
    }
    Some(out)
}

fn qml_path() -> Option<PathBuf> {
    if let Ok(p) = env::var("FLARIUM_SETTINGS_QML") {
        let p = PathBuf::from(p);
        if p.is_file() { return Some(p); }
    }
    for p in ["/usr/local/share/flarium/flarium-settings.qml", "/usr/share/flarium/flarium-settings.qml"] {
        let p = PathBuf::from(p);
        if p.is_file() { return Some(p); }
    }
    let local = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("qml/main.qml");
    if local.is_file() { Some(local) } else { None }
}

fn autotest_on() -> bool {
    env::var("FLARIUM_SETTINGS_AUTOTEST").map(|v| v == "1").unwrap_or(false)
}

fn autotest_delay(key: &str, default: u64) -> u64 {
    env::var(key).ok().and_then(|v| v.parse::<u64>().ok()).unwrap_or(default)
}

fn data_json(port: u16, token: &str) -> String {
    let profile = read_key(&setup_conf(), "DESKTOP_PROFILE").unwrap_or_else(|| "full".into());
    let auto = autotest_on();
    format!(
        "{{\"appearance\":{},\"night\":{},\"batterySaver\":{},\"textSize\":{},\"cursorSize\":{},\"profile\":{},\"about\":{},\"wallpaper\":{},\
\"bridgePort\":{},\"bridgeToken\":{},\"autotest\":{},\"autotestAction\":{},\"autotestValue\":{},\
\"autotestAction2\":{},\"autotestValue2\":{},\"autotestDelay\":{},\"autotestStepDelay\":{}}}",
        json_escape(&appearance()), json_escape(&night()), json_escape(&battery_saver()),
        json_escape(&text_size_support()), json_escape(&cursor_size_support()),
        json_escape(&profile), json_escape(&about_text()),
        json_escape(&wallpaper_path().map(|p| p.display().to_string()).unwrap_or_default()),
        port, json_escape(token),
        if auto { "true" } else { "false" },
        json_escape(&env::var("FLARIUM_SETTINGS_AUTOTEST_ACTION").unwrap_or_default()),
        json_escape(&env::var("FLARIUM_SETTINGS_AUTOTEST_VALUE").unwrap_or_default()),
        json_escape(&env::var("FLARIUM_SETTINGS_AUTOTEST_ACTION2").unwrap_or_default()),
        json_escape(&env::var("FLARIUM_SETTINGS_AUTOTEST_VALUE2").unwrap_or_default()),
        autotest_delay("FLARIUM_SETTINGS_AUTOTEST_DELAY_MS", 1200),
        autotest_delay("FLARIUM_SETTINGS_AUTOTEST_STEP_DELAY_MS", 5000),
    )
}

fn run_capture(bin: &str, args: &[&str]) -> (bool, String) {
    match Command::new(bin).args(args).output() {
        Ok(out) => {
            let mut msg = tool_output(&out);
            if msg.is_empty() {
                msg = if out.status.success() {
                    format!("{bin} finished.")
                } else {
                    format!("{bin} failed with exit {}.", out.status.code().unwrap_or(1))
                };
            }
            (out.status.success(), msg)
        }
        Err(e) => (false, format!("Cannot run {bin}: {e}")),
    }
}

// One action from the window. Returns the JSON the QML shows, with freshly
// re-read values so the window can refresh what it displays.
fn action_response(raw: &str) -> String {
    let action = json_field(raw, "action").unwrap_or_default();
    let value = json_field(raw, "value").unwrap_or_default();
    let (ok, message) = match action.as_str() {
        "appearance" => match set_appearance(&value) {
            Ok(m) => (true, m),
            Err(e) => (false, format!("Appearance change to '{value}' failed: {e}")),
        },
        "night" => match set_night(&value) {
            Ok(m) => (true, m),
            Err(e) => (false, format!("Night colour change to '{value}' failed: {e}")),
        },
        "battery-saver" => match set_battery_saver(&value) {
            Ok(m) => (true, m),
            Err(e) => (false, format!("Battery-saver change to '{value}' failed: {e}")),
        },
        "motion" => match set_motion(&value) {
            Ok(m) => (true, m),
            Err(e) => (false, format!("Motion change to '{value}' failed: {e}")),
        },
        "nudges" => match set_nudges(&value) {
            Ok(m) => (true, m),
            Err(e) => (false, format!("Update nudges change to '{value}' failed: {e}")),
        },
        "text-size" => match set_text_size(&value, false) {
            Ok(out) => (true, out.message),
            Err(e) => (false, format!("Text size change to '{value}' failed: {e}")),
        },
        "cursor-size" => match set_cursor_size(&value, false) {
            Ok(out) => (true, out.message),
            Err(e) => (false, format!("Cursor size change to '{value}' failed: {e}")),
        },
        "updates" => run_capture("flarium-update", &["check"]),
        "wallpaper" => match wallpaper_path() {
            Some(path) => run_capture("plasma-apply-wallpaperimage", &[&path.display().to_string()]),
            None => (false, "Flairium wallpaper is not installed.".into()),
        },
        "mode" => run_capture("flarium-mode", &[]),
        "system-settings" => run_capture("systemsettings", &[]),
        "about" => (true, about_text()),
        "refresh" => (true, "Values refreshed from disk.".into()),
        other => (false, format!("Unknown action: {other}")),
    };
    let profile = read_key(&setup_conf(), "DESKTOP_PROFILE").unwrap_or_else(|| "full".into());
    let mut message = message;
    if message.len() > 8000 { message.truncate(8000); }
    format!(
        "{{\"ok\":{},\"message\":{},\"appearance\":{},\"night\":{},\"batterySaver\":{},\"textSize\":{},\"cursorSize\":{},\"profile\":{},\"about\":{},\"wallpaper\":{}}}",
        if ok { "true" } else { "false" },
        json_escape(&message),
        json_escape(&appearance()),
        json_escape(&night()),
        json_escape(&battery_saver()),
        json_escape(&text_size_support()),
        json_escape(&cursor_size_support()),
        json_escape(&profile),
        json_escape(&about_text()),
        json_escape(&wallpaper_path().map(|p| p.display().to_string()).unwrap_or_default()),
    )
}

fn token_matches(a: &str, b: &str) -> bool {
    if a.len() != b.len() { return false; }
    let mut diff = 0u8;
    for (x, y) in a.bytes().zip(b.bytes()) { diff |= x ^ y; }
    diff == 0
}

fn write_http(stream: &mut TcpStream, status: &str, body: &str) {
    let header = format!(
        "HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nAccess-Control-Allow-Origin: *\r\nAccess-Control-Allow-Headers: Content-Type\r\nAccess-Control-Allow-Methods: POST, OPTIONS\r\nConnection: close\r\n\r\n",
        body.len());
    let _ = stream.write_all(header.as_bytes());
    let _ = stream.write_all(body.as_bytes());
    let _ = stream.flush();
}

fn serve_client(mut stream: TcpStream, token: &str) {
    let _ = stream.set_read_timeout(Some(Duration::from_secs(10)));
    let mut buf = Vec::new();
    let mut chunk = [0u8; 4096];
    let mut header_end = None;
    let mut content_length = 0usize;
    loop {
        match stream.read(&mut chunk) {
            Ok(0) => break,
            Ok(n) => {
                buf.extend_from_slice(&chunk[..n]);
                if header_end.is_none() {
                    if let Some(pos) = buf.windows(4).position(|w| w == b"\r\n\r\n") {
                        header_end = Some(pos + 4);
                        let head = String::from_utf8_lossy(&buf[..pos]).to_lowercase();
                        for line in head.lines() {
                            if let Some(v) = line.strip_prefix("content-length:") {
                                content_length = v.trim().parse().unwrap_or(0);
                            }
                        }
                    }
                }
                if let Some(end) = header_end {
                    if buf.len() >= end + content_length { break; }
                }
                if buf.len() > 65536 { break; }
            }
            Err(_) => break,
        }
    }
    let Some(end) = header_end else { return; };
    let head = String::from_utf8_lossy(&buf[..end - 4]).to_string();
    let first = head.lines().next().unwrap_or("");
    let mut parts = first.split_whitespace();
    let method = parts.next().unwrap_or("");
    let path = parts.next().unwrap_or("");
    if method == "OPTIONS" {
        write_http(&mut stream, "204 No Content", "");
        return;
    }
    if method != "POST" || path != "/action" {
        write_http(&mut stream, "404 Not Found", "{\"ok\":false,\"message\":\"not found\"}");
        return;
    }
    let body = String::from_utf8_lossy(&buf[end..end + content_length.min(buf.len().saturating_sub(end))]).to_string();
    let got = json_field(&body, "token").unwrap_or_default();
    if !token_matches(&got, token) {
        write_http(&mut stream, "403 Forbidden", "{\"ok\":false,\"message\":\"bad token\"}");
        return;
    }
    let response = action_response(&body);
    write_http(&mut stream, "200 OK", &response);
}

fn make_token() -> String {
    let mut bytes = [0u8; 16];
    if let Ok(mut f) = fs::File::open("/dev/urandom") {
        let _ = f.read_exact(&mut bytes);
    }
    let mut out = String::new();
    for b in bytes { out.push_str(&format!("{:02x}", b)); }
    if out.chars().all(|c| c == '0') {
        let nanos = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_nanos()).unwrap_or(0);
        out = format!("{:032x}", nanos ^ (std::process::id() as u128));
    }
    out
}

fn open_window() -> i32 {
    let Some(src) = qml_path() else { eprintln!("flarium-settings: QML window file not found"); return 1; };
    let template = match fs::read_to_string(&src) {
        Ok(t) => t, Err(e) => { eprintln!("flarium-settings: cannot read {}: {e}", src.display()); return 1; }
    };
    if !template.contains("@FLARIUM_DATA@") {
        eprintln!("flarium-settings: {} has no @FLARIUM_DATA@", src.display()); return 1;
    }
    let listener = match TcpListener::bind("127.0.0.1:0") {
        Ok(l) => l,
        Err(e) => { eprintln!("flarium-settings: cannot bind local bridge: {e}"); return 1; }
    };
    let port = match listener.local_addr() {
        Ok(a) => a.port(),
        Err(e) => { eprintln!("flarium-settings: cannot read bridge address: {e}"); return 1; }
    };
    let token = make_token();
    let qml = template.replace("@FLARIUM_DATA@", &data_json(port, &token));
    let xdg = env::var("XDG_DATA_HOME").unwrap_or_else(|_| format!("{}/.local/share", env::var("HOME").unwrap_or_else(|_| "/tmp".into())));
    let pkg = PathBuf::from(xdg).join("plasma/plasmoids").join(PLUGIN);
    if let Err(e) = fs::create_dir_all(pkg.join("contents/ui")) {
        eprintln!("flarium-settings: cannot create {}: {e}", pkg.display()); return 1;
    }
    if let Err(e) = fs::write(pkg.join("contents/ui/main.qml"), qml) {
        eprintln!("flarium-settings: cannot write QML: {e}"); return 1;
    }
    let meta = format!(
        "{{\n  \"KPlugin\": {{\n    \"Id\": \"{PLUGIN}\",\n    \"Name\": \"Flair Settings\",\n    \"Description\": \"Everyday FlairiumOS settings\",\n    \"Icon\": \"flarium-settings\",\n    \"Authors\": [{{ \"Name\": \"OpenFiddles\" }}],\n    \"Category\": \"Settings\",\n    \"Version\": \"{VERSION}\",\n    \"License\": \"MIT\"\n  }},\n  \"KPackageStructure\": \"Plasma/Applet\",\n  \"X-Plasma-API-Minimum-Version\": \"6.0\"\n}}\n");
    if let Err(e) = fs::write(pkg.join("metadata.json"), meta) {
        eprintln!("flarium-settings: cannot write metadata: {e}"); return 1;
    }

    let stop = Arc::new(AtomicBool::new(false));
    let stop_thread = stop.clone();
    let token_thread = token.clone();
    let server = thread::spawn(move || {
        let _ = listener.set_nonblocking(true);
        while !stop_thread.load(Ordering::Relaxed) {
            match listener.accept() {
                Ok((stream, _)) => {
                    let _ = stream.set_nonblocking(false);
                    serve_client(stream, &token_thread);
                }
                Err(ref e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                    thread::sleep(Duration::from_millis(50));
                }
                Err(_) => thread::sleep(Duration::from_millis(50)),
            }
        }
    });

    let mut child = match Command::new("plasmawindowed").arg(PLUGIN)
        .stdout(Stdio::piped()).stderr(Stdio::piped()).spawn() {
        Ok(c) => c,
        Err(e) => {
            eprintln!("flarium-settings: cannot start plasmawindowed: {e}");
            stop.store(true, Ordering::Relaxed);
            let _ = server.join();
            return 1;
        }
    };
    let lines = Arc::new(Mutex::new(Vec::<String>::new()));
    let mut readers = Vec::new();
    if let Some(out) = child.stdout.take() {
        let sink = lines.clone();
        readers.push(thread::spawn(move || {
            for line in BufReader::new(out).lines().map_while(Result::ok) {
                println!("{line}");
                let _ = std::io::stdout().flush();
                if let Ok(mut g) = sink.lock() { g.push(line); if g.len() > 500 { let n = g.len() - 300; g.drain(0..n); } }
            }
        }));
    }
    if let Some(err) = child.stderr.take() {
        let sink = lines.clone();
        readers.push(thread::spawn(move || {
            for line in BufReader::new(err).lines().map_while(Result::ok) {
                eprintln!("{line}");
                let _ = std::io::stderr().flush();
                if let Ok(mut g) = sink.lock() { g.push(line); if g.len() > 500 { let n = g.len() - 300; g.drain(0..n); } }
            }
        }));
    }
    let status = child.wait();
    stop.store(true, Ordering::Relaxed);
    let _ = server.join();
    for r in readers { let _ = r.join(); }
    match status {
        Ok(s) => s.code().unwrap_or(1),
        Err(e) => { eprintln!("flarium-settings: plasmawindowed failed: {e}"); 1 }
    }
}

fn parse_size_args<'a>(args: &'a [String], cmd: &str) -> Result<(Option<&'a str>, bool, bool), String> {
    let mut json = false;
    let mut dry = false;
    let mut value: Option<&str> = None;
    for arg in args {
        match arg.as_str() {
            "--json" => json = true,
            "--dry-run" => dry = true,
            s if s.starts_with('-') => return Err(format!("{cmd} does not take {s}")),
            s => {
                if value.is_some() { return Err(format!("{cmd} takes one step")); }
                value = Some(s);
            }
        }
    }
    Ok((value, json, dry))
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    let code = match args.first().map(|s| s.as_str()) {
        None => open_window(),
        Some("--window") | Some("window") => open_window(),
        Some("--version") | Some("-V") => { println!("{APP} {VERSION}"); 0 }
        Some("--help") | Some("-h") | Some("help") => { usage(); 0 }
        Some("show") => match args.get(1).map(|s| s.as_str()) {
            None => { show(); 0 },
            Some("--json") if args.len() == 2 => show_json(),
            Some(other) => {
                eprintln!("flarium-settings: show does not take {other} (usage: flarium-settings show [--json])");
                2
            }
        },
        Some("appearance") => match args.get(1) {
            None => cmd_appearance(false),
            Some(v) if v == "--json" && args.len() == 2 => cmd_appearance(true),
            Some(v) if args.len() == 2 => match set_appearance(v) {
                Ok(msg) => {
                    let stored = if expected_scheme(&appearance()) == "Flarium" { "ember" } else { "breeze" };
                    println!("appearance: {stored} ({})", expected_scheme(stored));
                    println!("{msg}");
                    0
                }
                Err(e) => {
                    let stored = match v.as_str() {
                        "ember" | "Ember" => "ember",
                        "breeze" | "breeze-dark" | "Breeze" => "breeze",
                        _ => v.as_str(),
                    };
                    eprintln!("flarium-settings: appearance {stored} FAILED: {e}");
                    if !matches!(v.as_str(), "ember" | "Ember" | "breeze" | "breeze-dark" | "Breeze") { 2 } else { 1 }
                }
            },
            _ => { eprintln!("flarium-settings: appearance takes ember, breeze or --json"); 2 }
        },
        Some("night") => match args.get(1) {
            None => cmd_night(false),
            Some(v) if v == "--json" && args.len() == 2 => cmd_night(true),
            Some(v) if args.len() == 2 => match set_night(v) {
                Ok(msg) => { println!("{msg}"); 0 }
                Err(e) => {
                    eprintln!("flarium-settings: night {v} FAILED: {e}");
                    if !matches!(v.as_str(), "on" | "true" | "1" | "off" | "false" | "0") { 2 } else { 1 }
                }
            },
            _ => { eprintln!("flarium-settings: night takes on, off or --json"); 2 }
        },
        Some("battery-saver") => match args.get(1).map(|s| s.as_str()) {
            None => cmd_battery_saver(false),
            Some("--json") if args.len() == 2 => cmd_battery_saver(true),
            Some(v) if args.len() == 2 => match set_battery_saver(v) {
                Ok(msg) => { println!("{msg}"); 0 }
                Err(e) => {
                    eprintln!("flarium-settings: battery-saver {v} FAILED: {e}");
                    if !matches!(v, "on" | "true" | "1" | "off" | "false" | "0") { 2 } else { 1 }
                }
            },
            _ => { eprintln!("flarium-settings: battery-saver takes on, off or --json"); 2 }
        },
        Some("motion") => match args.get(1).map(|s| s.as_str()) {
            None => cmd_motion(false),
            Some("--json") if args.len() == 2 => cmd_motion(true),
            Some(v) if args.len() == 2 => match set_motion(v) {
                Ok(msg) => { println!("{msg}"); 0 }
                Err(e) => { eprintln!("flarium-settings: motion {v} FAILED: {e}"); 2 }
            },
            _ => { eprintln!("flarium-settings: motion takes full, reduced or --json"); 2 }
        },
        Some("nudges") | Some("update-nudges") => match args.get(1).map(|s| s.as_str()) {
            None => cmd_nudges(false),
            Some("--json") if args.len() == 2 => cmd_nudges(true),
            Some(v) if args.len() == 2 => match set_nudges(v) {
                Ok(msg) => { println!("{msg}"); 0 }
                Err(e) => { eprintln!("flarium-settings: nudges {v} FAILED: {e}"); 2 }
            },
            _ => { eprintln!("flarium-settings: nudges takes on, quiet or --json"); 2 }
        },
        Some("text-size") => match parse_size_args(&args[1..], "text-size") {
            Err(e) => { eprintln!("flarium-settings: {e}"); 2 }
            Ok((None, json, false)) => cmd_text_size(json),
            Ok((None, _, true)) => {
                eprintln!("flarium-settings: text-size --dry-run needs 100, 125 or 150");
                2
            }
            Ok((Some(v), json, dry)) => match set_text_size(v, dry) {
                Ok(out) => {
                    if json {
                        let num: u32 = v.trim_end_matches('%').parse().unwrap_or(0);
                        println!("{}", json_apply_result("text_size", num, &out, dry));
                    } else {
                        println!("{}", out.message);
                    }
                    0
                }
                Err(e) => {
                    eprintln!("flarium-settings: text-size {v} FAILED: {e}");
                    if matches!(v.trim_end_matches('%'), "100" | "125" | "150") { 1 } else { 2 }
                }
            },
        },
        Some("cursor-size") => match parse_size_args(&args[1..], "cursor-size") {
            Err(e) => { eprintln!("flarium-settings: {e}"); 2 }
            Ok((None, json, false)) => cmd_cursor_size(json),
            Ok((None, _, true)) => {
                eprintln!("flarium-settings: cursor-size --dry-run needs 24, 32 or 48");
                2
            }
            Ok((Some(v), json, dry)) => match set_cursor_size(v, dry) {
                Ok(out) => {
                    if json {
                        let num: u32 = v.trim_end_matches("px").parse().unwrap_or(0);
                        println!("{}", json_apply_result("cursor_size", num, &out, dry));
                    } else {
                        println!("{}", out.message);
                    }
                    0
                }
                Err(e) => {
                    eprintln!("flarium-settings: cursor-size {v} FAILED: {e}");
                    if matches!(v.trim_end_matches("px"), "24" | "32" | "48") { 1 } else { 2 }
                }
            },
        },
        Some("support-card") => match args.get(1).map(|s| s.as_str()) {
            None => cmd_support_card(false),
            Some("--json") if args.len() == 2 => cmd_support_card(true),
            _ => { eprintln!("flarium-settings: support-card takes only --json"); 2 }
        },
        Some("update") => run_cmd("flarium-update", &["check"]),
        Some(other) => { eprintln!("flarium-settings: unknown command: {other}"); usage(); 2 }
    };
    if code != 0 { std::process::exit(code); }
}
