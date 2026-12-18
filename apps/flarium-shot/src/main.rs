//! flarium-shot -- Flair Shot, screenshots on FlairiumOS.
//! Uses spectacle on X11 and grim on Wayland. Std-only Rust + QML window.
use std::env;
use std::fs;
use std::path::PathBuf;
use std::process::Command;
use std::thread;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

const VERSION: &str = "0.2.0";
const APP: &str = "flarium-shot";
const PLUGIN: &str = "org.flarium.shot";

fn shot_dir() -> PathBuf {
    if let Ok(d) = env::var("FLARIUM_SHOT_DIR") { return PathBuf::from(d); }
    let home = env::var("HOME").unwrap_or_else(|_| "/tmp".into());
    PathBuf::from(home).join("Pictures/Screenshots")
}

fn epoch() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

fn default_out() -> PathBuf {
    shot_dir().join(format!("shot-{}.png", epoch()))
}

fn on_wayland() -> bool {
    env::var("WAYLAND_DISPLAY").map(|v| !v.is_empty()).unwrap_or(false)
}

fn run(bin: &str, args: &[&str]) -> Result<(), std::io::Error> {
    let status = Command::new(bin).args(args).status()?;
    if status.success() { Ok(()) } else { Err(std::io::Error::new(std::io::ErrorKind::Other, format!("{bin} exited {}", status))) }
}

fn has_cmd(bin: &str) -> bool {
    env::var_os("PATH").map(|paths| env::split_paths(&paths).any(|p| p.join(bin).is_file())).unwrap_or(false)
}

fn ensure_parent(path: &PathBuf) -> Result<(), std::io::Error> {
    if let Some(p) = path.parent() { fs::create_dir_all(p)?; }
    Ok(())
}

fn capture(mode: &str, out: &PathBuf) -> i32 {
    ensure_parent(out).ok();
    let out_s = out.display().to_string();
    let result: Result<(), std::io::Error> = match mode {
        "full" => {
            if on_wayland() && has_cmd("grim") {
                run("grim", &[&out_s]).or_else(|_| run("spectacle", &["-b", "-n", "-f", "-o", &out_s]))
            } else {
                run("spectacle", &["-b", "-n", "-f", "-o", &out_s])
            }
        }
        "window" => run("spectacle", &["-b", "-n", "-a", "-o", &out_s]),
        "region" => {
            if on_wayland() && has_cmd("grim") && has_cmd("slurp") {
                let geom = Command::new("slurp").output();
                match geom {
                    Ok(g) if g.status.success() => {
                        let g = String::from_utf8_lossy(&g.stdout).trim().to_string();
                        run("grim", &["-g", &g, &out_s])
                    }
                    _ => run("spectacle", &["-b", "-n", "-r", "-o", &out_s]),
                }
            } else {
                run("spectacle", &["-b", "-n", "-r", "-o", &out_s])
            }
        }
        "delayed" => {
            thread::sleep(Duration::from_secs(3));
            if on_wayland() && has_cmd("grim") {
                run("grim", &[&out_s]).or_else(|_| run("spectacle", &["-b", "-n", "-f", "-o", &out_s]))
            } else {
                run("spectacle", &["-b", "-n", "-f", "-o", &out_s])
            }
        }
        _ => {
            eprintln!("flarium-shot: mode must be full, window, region or delayed");
            return 2;
        }
    };
    match result {
        Ok(()) if out.is_file() => { println!("{}", out.display()); 0 }
        Ok(()) => { eprintln!("flarium-shot: capture finished but {} was not written", out.display()); 1 }
        Err(e) => { eprintln!("flarium-shot: capture failed: {e}"); 1 }
    }
}

fn recent() -> Vec<PathBuf> {
    let mut files: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(shot_dir()) {
        for e in rd.flatten() {
            let p = e.path();
            if p.extension().and_then(|s| s.to_str()) == Some("png") { files.push(p); }
        }
    }
    files.sort_by(|a, b| b.file_name().cmp(&a.file_name()));
    files
}

fn usage() {
    println!("flarium-shot {VERSION} -- Flair Shot screenshots\n\
usage: flarium-shot [--window]\n\
       flarium-shot full [out.png]\n\
       flarium-shot window [out.png]\n\
       flarium-shot region [out.png]\n\
       flarium-shot delayed [secs] [out.png]\n\
       flarium-shot list\n\
       flarium-shot --version");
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
    if let Ok(p) = env::var("FLARIUM_SHOT_QML") {
        let p = PathBuf::from(p);
        if p.is_file() { return Some(p); }
    }
    for p in ["/usr/local/share/flarium/flarium-shot.qml", "/usr/share/flarium/flarium-shot.qml"] {
        let p = PathBuf::from(p);
        if p.is_file() { return Some(p); }
    }
    let local = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("qml/main.qml");
    if local.is_file() { Some(local) } else { None }
}

fn data_json() -> String {
    let files = recent();
    let mut s = String::from("{\"shots\":[");
    for (i, p) in files.iter().take(24).enumerate() {
        if i > 0 { s.push(','); }
        let name = p.file_name().and_then(|n| n.to_str()).unwrap_or("shot.png");
        s.push_str(&format!("{{\"name\":{},\"path\":{}}}", json_escape(name), json_escape(&p.display().to_string())));
    }
    s.push_str("],\"dir\":");
    s.push_str(&json_escape(&shot_dir().display().to_string()));
    s.push('}');
    s
}

fn handle_action(raw: &str) -> i32 {
    let action = json_field(raw, "action").unwrap_or_default();
    match action.as_str() {
        "capture" | "delayed" | "full" | "window" | "region" => {
            let mode = if action == "capture" {
                json_field(raw, "mode").unwrap_or_else(|| "full".into())
            } else { action };
            capture(&mode, &default_out())
        }
        "refresh" => 0,
        other => { eprintln!("flarium-shot: unknown action: {other}"); 2 }
    }
}

fn open_window() -> i32 {
    let Some(src) = qml_path() else { eprintln!("flarium-shot: QML window file not found"); return 1; };
    let template = match fs::read_to_string(&src) {
        Ok(t) => t, Err(e) => { eprintln!("flarium-shot: cannot read {}: {e}", src.display()); return 1; }
    };
    if !template.contains("@FLARIUM_DATA@") {
        eprintln!("flarium-shot: {} has no @FLARIUM_DATA@", src.display()); return 1;
    }
    let qml = template.replace("@FLARIUM_DATA@", &data_json());
    let xdg = env::var("XDG_DATA_HOME").unwrap_or_else(|_| format!("{}/.local/share", env::var("HOME").unwrap_or_else(|_| "/tmp".into())));
    let pkg = PathBuf::from(xdg).join("plasma/plasmoids").join(PLUGIN);
    if let Err(e) = fs::create_dir_all(pkg.join("contents/ui")) {
        eprintln!("flarium-shot: cannot create {}: {e}", pkg.display()); return 1;
    }
    if let Err(e) = fs::write(pkg.join("contents/ui/main.qml"), qml) {
        eprintln!("flarium-shot: cannot write QML: {e}"); return 1;
    }
    let meta = format!(
        "{{\n  \"KPlugin\": {{\n    \"Id\": \"{PLUGIN}\",\n    \"Name\": \"Flair Shot\",\n    \"Description\": \"FlairiumOS screenshots\",\n    \"Icon\": \"flarium-shot\",\n    \"Authors\": [{{ \"Name\": \"OpenFiddles\" }}],\n    \"Category\": \"Graphics\",\n    \"Version\": \"{VERSION}\",\n    \"License\": \"MIT\"\n  }},\n  \"KPackageStructure\": \"Plasma/Applet\",\n  \"X-Plasma-API-Minimum-Version\": \"6.0\"\n}}\n");
    if let Err(e) = fs::write(pkg.join("metadata.json"), meta) {
        eprintln!("flarium-shot: cannot write metadata: {e}"); return 1;
    }
    let out = match Command::new("plasmawindowed").arg(PLUGIN).output() {
        Ok(o) => o, Err(e) => { eprintln!("flarium-shot: cannot start plasmawindowed: {e}"); return 1; }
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
        Some("--window") => open_window(),
        Some("--version") | Some("-V") => { println!("{APP} {VERSION}"); 0 }
        Some("--help") | Some("-h") | Some("help") => { usage(); 0 }
        Some("full") | Some("window") | Some("region") => {
            let mode = args[0].as_str();
            let out = args.get(1).map(PathBuf::from).unwrap_or_else(default_out);
            capture(mode, &out)
        }
        Some("delayed") => {
            let mut idx = 1;
            if let Some(a) = args.get(1) {
                if let Ok(secs) = a.parse::<u64>() {
                    thread::sleep(Duration::from_secs(secs));
                    idx = 2;
                } else {
                    thread::sleep(Duration::from_secs(3));
                }
            } else {
                thread::sleep(Duration::from_secs(3));
            }
            let out = args.get(idx).map(PathBuf::from).unwrap_or_else(default_out);
            capture("full", &out)
        }
        Some("list") => {
            for p in recent() { println!("{}", p.display()); }
            0
        }
        Some(other) => { eprintln!("flarium-shot: unknown command: {other}"); usage(); 2 }
    };
    if code != 0 { std::process::exit(code); }
}
