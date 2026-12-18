//! flarium-settings -- Flair Settings, the everyday FlairiumOS settings pages.
//! Std-only Rust backend: settings file + Plasma-facing tools, CLI and QML.
use std::env;
use std::fs;
use std::path::PathBuf;
use std::process::Command;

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

fn setup_conf() -> PathBuf {
    PathBuf::from(env::var("FLARIUM_SETUP_CONF").unwrap_or_else(|_| "/etc/flarium/setup.conf".into()))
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

fn appearance() -> String {
    read_key(&settings_file(), "APPEARANCE").unwrap_or_else(|| "ember".into())
}

fn night() -> String {
    let kwinrc = home_file(".config/kwinrc");
    let mut section = String::new();
    if let Ok(text) = fs::read_to_string(&kwinrc) {
        for line in text.lines() {
            let t = line.trim();
            if t.starts_with('[') && t.ends_with(']') {
                section = t[1..t.len() - 1].to_string();
            } else if section == "NightColor" {
                if let Some(rest) = t.strip_prefix("Active=") {
                    return if rest.trim().eq_ignore_ascii_case("true") { "on".into() } else { "off".into() };
                }
            }
        }
    }
    "off".into()
}

fn kwin_night_on(on: bool) -> std::io::Result<()> {
    if let Ok(out) = Command::new("sh").arg("-c")
        .arg(format!("command -v kwriteconfig6 >/dev/null 2>&1 && kwriteconfig6 --file kwinrc --group NightColor --key Active {} || command -v kwriteconfig5 >/dev/null 2>&1 && kwriteconfig5 --file kwinrc --group NightColor --key Active {}", if on { "true" } else { "false" }, if on { "true" } else { "false" }))
        .output()
    {
        if out.status.success() { return Ok(()); }
    }
    let kwinrc = home_file(".config/kwinrc");
    if let Some(parent) = kwinrc.parent() { fs::create_dir_all(parent)?; }
    let text = fs::read_to_string(&kwinrc).unwrap_or_default();
    let mut lines: Vec<String> = Vec::new();
    let mut section = String::new();
    let mut wrote = false;
    let mut has_section = false;
    for line in text.lines() {
        let t = line.trim();
        if t.starts_with('[') && t.ends_with(']') {
            if section == "NightColor" && !wrote {
                lines.push(format!("Active={}", if on { "true" } else { "false" }));
                wrote = true;
            }
            section = t[1..t.len() - 1].to_string();
            if section == "NightColor" { has_section = true; }
            lines.push(line.to_string());
        } else if section == "NightColor" && t.starts_with("Active=") {
            lines.push(format!("Active={}", if on { "true" } else { "false" }));
            wrote = true;
        } else {
            lines.push(line.to_string());
        }
    }
    if !has_section {
        lines.push("[NightColor]".into());
        lines.push(format!("Active={}", if on { "true" } else { "false" }));
    } else if !wrote {
        lines.push(format!("Active={}", if on { "true" } else { "false" }));
    }
    fs::write(&kwinrc, lines.join("\n") + "\n")
}

fn run_cmd(bin: &str, args: &[&str]) -> i32 {
    match Command::new(bin).args(args).status() {
        Ok(s) => s.code().unwrap_or(1),
        Err(e) => { eprintln!("flarium-settings: cannot run {bin}: {e}"); 1 }
    }
}

fn set_appearance(value: &str) -> i32 {
    let scheme = match value {
        "ember" | "Ember" => "Flarium",
        "breeze" | "breeze-dark" | "Breeze" => "BreezeDark",
        _ => { eprintln!("flarium-settings: appearance must be ember or breeze"); return 2; }
    };
    let stored = if scheme == "Flarium" { "ember" } else { "breeze" };
    if let Err(e) = write_key(&settings_file(), "APPEARANCE", stored) {
        eprintln!("flarium-settings: cannot write settings: {e}");
        return 1;
    }
    if Command::new("plasma-apply-colorscheme").arg(scheme).status().is_ok() {
        println!("appearance: {stored} ({scheme})");
        0
    } else {
        println!("appearance: {stored} (saved; plasma-apply-colorscheme not available)");
        0
    }
}

fn set_night(state: &str) -> i32 {
    let on = match state {
        "on" | "true" | "1" => true,
        "off" | "false" | "0" => false,
        _ => { eprintln!("flarium-settings: night needs on or off"); return 2; }
    };
    if let Err(e) = kwin_night_on(on) {
        eprintln!("flarium-settings: cannot write kwinrc: {e}");
        return 1;
    }
    println!("night: {}", if on { "on" } else { "off" });
    0
}

fn about_text() -> String {
    let text = fs::read_to_string("/etc/flarium-build").unwrap_or_default();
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

fn show() {
    let profile = read_key(&setup_conf(), "DESKTOP_PROFILE").unwrap_or_else(|| "full (default)".into());
    println!("Flair Settings {VERSION}");
    println!("appearance: {}", appearance());
    println!("night: {}", night());
    println!("desktop profile: {}", profile);
    println!("wallpaper: {}", wallpaper_path().map(|p| p.display().to_string()).unwrap_or_else(|| "missing".into()));
    println!("updates: run `flarium-settings update`");
    print!("{}", about_text());
}

fn usage() {
    println!("flarium-settings {VERSION} -- Flair Settings\n\
usage: flarium-settings [--window]\n\
       flarium-settings show\n\
       flarium-settings appearance ember|breeze\n\
       flarium-settings night on|off\n\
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

fn data_json() -> String {
    let profile = read_key(&setup_conf(), "DESKTOP_PROFILE").unwrap_or_else(|| "full".into());
    format!("{{\"appearance\":{},\"night\":{},\"profile\":{},\"about\":{},\"wallpaper\":{}}}",
        json_escape(&appearance()), json_escape(&night()), json_escape(&profile),
        json_escape(&about_text()),
        json_escape(&wallpaper_path().map(|p| p.display().to_string()).unwrap_or_default()))
}

fn handle_action(raw: &str) -> i32 {
    let action = json_field(raw, "action").unwrap_or_default();
    match action.as_str() {
        "appearance" => {
            let value = json_field(raw, "value").unwrap_or_else(|| "ember".into());
            set_appearance(&value)
        }
        "night" => {
            let value = json_field(raw, "value").unwrap_or_else(|| "off".into());
            set_night(&value)
        }
        "updates" => run_cmd("flarium-update", &["check"]),
        "wallpaper" => {
            if let Some(path) = wallpaper_path() {
                run_cmd("plasma-apply-wallpaperimage", &[&path.display().to_string()])
            } else {
                eprintln!("flarium-settings: Flarium wallpaper is not installed"); 1
            }
        }
        "mode" => run_cmd("flarium-mode", &[]),
        "system-settings" => run_cmd("systemsettings", &[]),
        "about" => { print!("{}", about_text()); 0 }
        "refresh" => 0,
        other => { eprintln!("flarium-settings: unknown action: {other}"); 2 }
    }
}

fn open_window() -> i32 {
    let Some(src) = qml_path() else { eprintln!("flarium-settings: QML window file not found"); return 1; };
    let template = match fs::read_to_string(&src) {
        Ok(t) => t, Err(e) => { eprintln!("flarium-settings: cannot read {}: {e}", src.display()); return 1; }
    };
    if !template.contains("@FLARIUM_DATA@") {
        eprintln!("flarium-settings: {} has no @FLARIUM_DATA@", src.display()); return 1;
    }
    let qml = template.replace("@FLARIUM_DATA@", &data_json());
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
    let out = match Command::new("plasmawindowed").arg(PLUGIN).output() {
        Ok(o) => o, Err(e) => { eprintln!("flarium-settings: cannot start plasmawindowed: {e}"); return 1; }
    };
    let combined = format!("{}{}", String::from_utf8_lossy(&out.stdout), String::from_utf8_lossy(&out.stderr));
    for line in combined.lines() {
        if let Some(at) = line.find("FLARIUM_ACTION ") {
            return handle_action(line[at + "FLARIUM_ACTION ".len()..].trim());
        }
    }
    if out.status.success() { 0 } else { out.status.code().unwrap_or(1) }
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    let code = match args.first().map(|s| s.as_str()) {
        None => open_window(),
        Some("--window") | Some("window") => open_window(),
        Some("--version") | Some("-V") => { println!("{APP} {VERSION}"); 0 }
        Some("--help") | Some("-h") | Some("help") => { usage(); 0 }
        Some("show") => { show(); 0 }
        Some("appearance") => match args.get(1) {
            Some(v) => set_appearance(v),
            None => { eprintln!("flarium-settings: appearance needs ember or breeze"); 2 }
        },
        Some("night") => match args.get(1) {
            Some(v) => set_night(v),
            None => { eprintln!("flarium-settings: night needs on or off"); 2 }
        },
        Some("update") => run_cmd("flarium-update", &["check"]),
        Some(other) => { eprintln!("flarium-settings: unknown command: {other}"); usage(); 2 }
    };
    if code != 0 { std::process::exit(code); }
}
