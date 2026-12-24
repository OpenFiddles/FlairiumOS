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

// Quiet hours: a recorded nudges-off window, e.g. 22:00-07:00 (wraps
// midnight). Recorded only for now -- nothing that shows a nudge reads
// QUIET_HOURS yet, and the command says so instead of promising silence.
// `--at HH:MM` answers whether a given local time falls inside (start
// inclusive, end exclusive) so scripts and, later, the shell can ask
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

fn set_quiet_hours(value: &str) -> Result<String, String> {
    let stored = if value == "off" {
        "off".to_string()
    } else {
        let (a, b) = value.split_once('-')
            .ok_or("quiet-hours needs off or HH:MM-HH:MM")?;
        let start = parse_hhmm(a).ok_or("quiet-hours needs off or HH:MM-HH:MM")?;
        let end = parse_hhmm(b).ok_or("quiet-hours needs off or HH:MM-HH:MM")?;
        if start == end {
            return Err("quiet-hours start and end must differ".into());
        }
        format!("{}-{}", fmt_hhmm(start), fmt_hhmm(end))
    };
    write_key(&settings_file(), "QUIET_HOURS", &stored)
        .map_err(|e| format!("cannot save settings: {e}"))?;
    if stored == "off" {
        Ok("quiet hours: off".into())
    } else {
        Ok(format!("quiet hours: {stored} (recorded only; nothing silences nudges yet)"))
    }
}

fn cmd_quiet_hours(json: bool, at: Option<u16>) -> i32 {
    let label = quiet_hours_label();
    let active: Option<bool> = match (quiet_hours_read(), at) {
        (Some(None), Some(_)) => Some(false),
        (Some(Some((start, end))), Some(t)) => Some(quiet_active(start, end, t)),
        _ => None,
    };
    if json {
        let hours = match &label {
            Some(v) => json_escape(v),
            None => "null".into(),
        };
        let active = match active {
            Some(v) => v.to_string(),
            None => "null".into(),
        };
        println!("{{\"quiet_hours\":{hours},\"active\":{active}}}");
    } else {
        match &label {
            Some(v) if v == "off" && !quiet_hours_recorded() =>
                println!("quiet hours: off (default)"),
            Some(v) if v == "off" => println!("quiet hours: off"),
            Some(v) => println!("quiet hours: {v} (recorded only; nothing silences nudges yet)"),
            None => println!("quiet hours: unknown (recorded value is not off or HH:MM-HH:MM)"),
        }
        if let (Some(t), Some(on)) = (at, active) {
            println!("{} is {} quiet hours", fmt_hhmm(t), if on { "inside" } else { "outside" });
        }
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

fn charge_limit_support() -> String {
    match charge_limit_read() {
        Some(n) => format!("{n}"),
        None if charge_limit_recorded() => "unknown".into(),
        None => "100".into(),
    }
}

fn clock_support() -> String {
    match clock_read() {
        Some(n) => format!("{n}"),
        None if clock_recorded() => "unknown".into(),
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
        ("charge-limit".into(), charge_limit_support()),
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
    clock: Option<String>,
    charge_limit: Option<String>,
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
        clock: clock_read().map(|n| n.to_string()),
        charge_limit: charge_limit_read().map(|n| n.to_string()),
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
    match quiet_hours_label() {
        Some(v) if v == "off" && !quiet_hours_recorded() => println!("quiet hours: off (default)"),
        Some(v) => println!("quiet hours: {v}"),
        None => println!("quiet hours: unknown (recorded value is not off or HH:MM-HH:MM)"),
    }
    println!("text size: {}%", read.text_size.clone().unwrap_or_else(|| "100".into()));
    println!("cursor size: {}px", read.cursor_size.clone().unwrap_or_else(|| "24".into()));
    if let Some(clock) = &read.clock {
        println!("clock: {clock}-hour");
    } else if clock_recorded() {
        println!("clock: unknown (TimeFormat is not a 12-hour or 24-hour format)");
    } else {
        println!("clock: 24-hour (default)");
    }
    if let Some(limit) = &read.charge_limit {
        println!("charge limit: {limit}%");
    } else if charge_limit_recorded() {
        println!("charge limit: unknown (recorded value is not 80 or 100)");
    } else {
        println!("charge limit: 100% (default)");
    }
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
        format!("\"clock\":{}", json_opt(&read.clock)),
        format!("\"chargeLimit\":{}", json_opt(&read.charge_limit)),
        format!("\"quietHours\":{}", json_opt(&quiet_hours_label())),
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

