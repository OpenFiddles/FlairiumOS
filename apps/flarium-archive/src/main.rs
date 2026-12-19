//! flarium-archive -- Flair Archive, list/extract/create archives.
//! Engines: unzip/zip, 7zip and tar with gzip/xz. The flarium-archive AirCake
//! package requires them, so the image installs them with the app.
//! Extraction is traversal-guarded before anything is unpacked. Std-only Rust.
use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;

const VERSION: &str = "0.2.0";
const APP: &str = "flarium-archive";
const PLUGIN: &str = "org.flarium.archive";

fn kind(path: &str) -> Option<&'static str> {
    let lower = path.to_lowercase();
    if lower.ends_with(".zip") { Some("zip") }
    else if lower.ends_with(".7z") { Some("7z") }
    else if lower.ends_with(".tar.gz") || lower.ends_with(".tgz") || lower.ends_with(".tar.xz") || lower.ends_with(".txz") || lower.ends_with(".tar.bz2") || lower.ends_with(".tbz2") || lower.ends_with(".tar") { Some("tar") }
    else { None }
}

fn output_of(bin: &str, args: &[&str]) -> Result<String, String> {
    match Command::new(bin).args(args).output() {
        Ok(o) if o.status.success() => Ok(String::from_utf8_lossy(&o.stdout).into_owned()),
        Ok(o) => Err(format!("{}: {}", bin, String::from_utf8_lossy(&o.stderr).trim())),
        Err(e) => Err(format!("cannot run {bin}: {e}")),
    }
}

fn run_engine(bin: &str, args: &[&str]) -> Result<(), String> {
    match Command::new(bin).args(args).status() {
        Ok(s) if s.success() => Ok(()),
        Ok(s) => Err(format!("{bin} exited {}", s.code().unwrap_or(1))),
        Err(e) => Err(format!("cannot run {bin}: {e}")),
    }
}

fn run_7z(args: &[&str]) -> Result<(), String> {
    match Command::new("7z").args(args).status() {
        Ok(s) if s.success() => Ok(()),
        Ok(_) => run_engine("7zz", args),
        Err(_) => run_engine("7zz", args),
    }
}

fn entries(archive: &str) -> Result<Vec<String>, String> {
    let k = kind(archive).ok_or_else(|| format!("unsupported archive type: {archive}"))?;
    if !Path::new(archive).is_file() { return Err(format!("archive not found: {archive}")); }
    let text = match k {
        "zip" => output_of("unzip", &["-Z1", archive])?,
        "tar" => output_of("tar", &["-tf", archive])?,
        "7z" => {
            let raw = output_of("7z", &["l", "-slt", archive]).or_else(|_| output_of("7zz", &["l", "-slt", archive]))?;
            let mut items = Vec::new();
            for line in raw.lines() {
                if let Some(rest) = line.strip_prefix("Path = ") {
                    let item = rest.trim().to_string();
                    if item != archive && item != archive.trim_start_matches("./") { items.push(item); }
                }
            }
            return Ok(items);
        }
        _ => return Err("unsupported".into()),
    };
    Ok(text.lines().filter(|l| !l.trim().is_empty()).map(|l| l.to_string()).collect())
}

fn unsafe_entry(entry: &str) -> bool {
    if entry.starts_with('/') || entry.starts_with('\\') { return true; }
    let normalized = entry.replace('\\', "/");
    if normalized.split('/').any(|c| c == "..") { return true; }
    // Refuse a Windows drive prefix like C: too.
    if normalized.len() >= 2 && normalized.as_bytes()[1] == b':' { return true; }
    false
}

fn guard(archive: &str) -> Result<Vec<String>, String> {
    let list = entries(archive)?;
    for e in &list {
        if unsafe_entry(e) {
            return Err(format!("refused unsafe path '{}' in {}", e, archive));
        }
    }
    Ok(list)
}

fn extract(archive: &str, dest: &str) -> Result<(), String> {
    let k = kind(archive).ok_or_else(|| format!("unsupported archive type: {archive}"))?;
    guard(archive)?;
    fs::create_dir_all(dest).map_err(|e| format!("cannot create {dest}: {e}"))?;
    match k {
        "zip" => run_engine("unzip", &["-n", archive, "-d", dest]),
        "tar" => run_engine("tar", &["-xf", archive, "-C", dest]),
        "7z" => run_7z(&["x", "-y", &format!("-o{dest}"), archive]),
        _ => Err("unsupported".into()),
    }
}

fn create(out: &str, paths: &[String]) -> Result<(), String> {
    if paths.is_empty() { return Err("create needs at least one path".into()); }
    let lower = out.to_lowercase();
    if lower.ends_with(".zip") {
        let mut args: Vec<&str> = vec!["-r", out];
        for p in paths { args.push(p.as_str()); }
        let _ = fs::remove_file(out);
        run_engine("zip", &args)
    } else if lower.ends_with(".tar.gz") || lower.ends_with(".tgz") {
        let mut args: Vec<&str> = vec!["-czf", out];
        for p in paths { args.push(p.as_str()); }
        run_engine("tar", &args)
    } else if lower.ends_with(".tar.xz") || lower.ends_with(".txz") {
        let mut args: Vec<&str> = vec!["-cJf", out];
        for p in paths { args.push(p.as_str()); }
        run_engine("tar", &args)
    } else if lower.ends_with(".tar") {
        let mut args: Vec<&str> = vec!["-cf", out];
        for p in paths { args.push(p.as_str()); }
        run_engine("tar", &args)
    } else if lower.ends_with(".7z") {
        let mut args: Vec<&str> = vec!["a", out];
        for p in paths { args.push(p.as_str()); }
        run_7z(&args)
    } else {
        Err(format!("create: unsupported output type: {out}"))
    }
}

fn home_dir() -> PathBuf {
    PathBuf::from(env::var("HOME").unwrap_or_else(|_| "/tmp".into()))
}

fn scan_dir(dir: &Path, out: &mut Vec<PathBuf>) {
    let Ok(rd) = fs::read_dir(dir) else { return; };
    for e in rd.flatten() {
        let p = e.path();
        if p.is_file() {
            let s = p.display().to_string();
            if kind(&s).is_some() && !out.contains(&p) { out.push(p); }
        }
    }
}

fn scanned() -> Vec<PathBuf> {
    let home = home_dir();
    let mut out = Vec::new();
    for sub in ["Downloads", "Documents", ""] {
        let dir = if sub.is_empty() { home.clone() } else { home.join(sub) };
        scan_dir(&dir, &mut out);
    }
    out.sort();
    out
}

fn usage() {
    println!("flarium-archive {VERSION} -- Flair Archive\n\
usage: flarium-archive [--window [archive]]\n\
       flarium-archive open <archive>\n\
       flarium-archive list <archive>\n\
       flarium-archive extract <archive> [dest]\n\
       flarium-archive create <out.zip|out.tar.gz|out.7z> <paths...>\n\
       flarium-archive --version\n\
With an archive, the window shows its entries and extracts it.");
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
    if let Ok(p) = env::var("FLARIUM_ARCHIVE_QML") {
        let p = PathBuf::from(p);
        if p.is_file() { return Some(p); }
    }
    for p in ["/usr/local/share/flarium/flarium-archive.qml", "/usr/share/flarium/flarium-archive.qml"] {
        let p = PathBuf::from(p);
        if p.is_file() { return Some(p); }
    }
    let local = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("qml/main.qml");
    if local.is_file() { Some(local) } else { None }
}

fn data_json(opened: Option<(&str, &[String])>) -> String {
    let files = scanned();
    let mut s = String::from("{\"archives\":[");
    for (i, p) in files.iter().enumerate() {
        if i > 0 { s.push(','); }
        let name = p.file_name().and_then(|n| n.to_str()).unwrap_or("archive");
        let size = fs::metadata(p).map(|m| m.len()).unwrap_or(0);
        s.push_str(&format!("{{\"name\":{},\"path\":{},\"size\":{}}}",
            json_escape(name), json_escape(&p.display().to_string()), size));
    }
    s.push_str("],\"opened\":");
    match opened {
        Some((path, entries)) => {
            let name = Path::new(path).file_name().and_then(|n| n.to_str()).unwrap_or("archive");
            s.push_str(&format!("{{\"name\":{},\"path\":{},\"entries\":[",
                json_escape(name), json_escape(path)));
            for (i, e) in entries.iter().enumerate() {
                if i > 0 { s.push(','); }
                s.push_str(&json_escape(e));
            }
            s.push_str("]}");
        }
        None => s.push_str("null"),
    }
    s.push('}');
    s
}

fn handle_action(raw: &str) -> i32 {
    let action = json_field(raw, "action").unwrap_or_default();
    match action.as_str() {
        "list" => {
            let Some(path) = json_field(raw, "path") else { eprintln!("flarium-archive: list needs a path"); return 2; };
            match entries(&path) {
                Ok(list) => { for e in list { println!("{e}"); } 0 }
                Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
            }
        }
        "extract" => {
            let Some(path) = json_field(raw, "path") else { eprintln!("flarium-archive: extract needs a path"); return 2; };
            let dest = json_field(raw, "dest").unwrap_or_else(|| {
                let p = PathBuf::from(&path);
                let parent = p.parent().unwrap_or(Path::new("."));
                let stem = p.file_name().and_then(|s| s.to_str()).unwrap_or("archive");
                parent.join(format!("{}-extracted", stem)).display().to_string()
            });
            match extract(&path, &dest) {
                Ok(()) => { println!("extracted {path} -> {dest}"); 0 }
                Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
            }
        }
        "refresh" => 0,
        other => { eprintln!("flarium-archive: unknown action: {other}"); 2 }
    }
}

fn open_window(archive_arg: Option<String>) -> i32 {
    let opened_entries = match archive_arg {
        Some(path) => match entries(&path) {
            Ok(list) => {
                println!("flarium-archive: opened archive {} ({} entries)", path, list.len());
                Some((path, list))
            }
            Err(e) => {
                eprintln!("flarium-archive: {e}");
                return 1;
            }
        },
        None => None,
    };
    let Some(src) = qml_path() else { eprintln!("flarium-archive: QML window file not found"); return 1; };
    let template = match fs::read_to_string(&src) {
        Ok(t) => t, Err(e) => { eprintln!("flarium-archive: cannot read {}: {e}", src.display()); return 1; }
    };
    if !template.contains("@FLARIUM_DATA@") {
        eprintln!("flarium-archive: {} has no @FLARIUM_DATA@", src.display()); return 1;
    }
    let opened_ref = opened_entries.as_ref().map(|(p, e)| (p.as_str(), e.as_slice()));
    let qml = template.replace("@FLARIUM_DATA@", &data_json(opened_ref));
    let xdg = env::var("XDG_DATA_HOME").unwrap_or_else(|_| format!("{}/.local/share", env::var("HOME").unwrap_or_else(|_| "/tmp".into())));
    let pkg = PathBuf::from(xdg).join("plasma/plasmoids").join(PLUGIN);
    if let Err(e) = fs::create_dir_all(pkg.join("contents/ui")) {
        eprintln!("flarium-archive: cannot create {}: {e}", pkg.display()); return 1;
    }
    if let Err(e) = fs::write(pkg.join("contents/ui/main.qml"), qml) {
        eprintln!("flarium-archive: cannot write QML: {e}"); return 1;
    }
    let meta = format!(
        "{{\n  \"KPlugin\": {{\n    \"Id\": \"{PLUGIN}\",\n    \"Name\": \"Flair Archive\",\n    \"Description\": \"FlairiumOS archive manager\",\n    \"Icon\": \"flarium-archive\",\n    \"Authors\": [{{ \"Name\": \"OpenFiddles\" }}],\n    \"Category\": \"Utility\",\n    \"Version\": \"{VERSION}\",\n    \"License\": \"MIT\"\n  }},\n  \"KPackageStructure\": \"Plasma/Applet\",\n  \"X-Plasma-API-Minimum-Version\": \"6.0\"\n}}\n");
    if let Err(e) = fs::write(pkg.join("metadata.json"), meta) {
        eprintln!("flarium-archive: cannot write metadata: {e}"); return 1;
    }
    let out = match Command::new("plasmawindowed").arg(PLUGIN).output() {
        Ok(o) => o, Err(e) => { eprintln!("flarium-archive: cannot start plasmawindowed: {e}"); return 1; }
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
        None => open_window(None),
        Some("--window") | Some("window") => open_window(args.get(1).cloned()),
        Some("open") => {
            let Some(path) = args.get(1) else { eprintln!("flarium-archive: open needs an archive"); exit(2); };
            open_window(Some(path.clone()))
        }
        Some("--version") | Some("-V") => { println!("{APP} {VERSION}"); 0 }
        Some("--help") | Some("-h") | Some("help") => { usage(); 0 }
        Some("list") => match args.get(1) {
            Some(path) => match entries(path) {
                Ok(list) => { for e in list { println!("{e}"); } 0 }
                Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
            },
            None => { eprintln!("flarium-archive: list needs an archive"); 2 }
        },
        Some("extract") => match args.get(1) {
            Some(path) => {
                let dest = args.get(2).cloned().unwrap_or_else(|| ".".into());
                match extract(path, &dest) {
                    Ok(()) => { println!("extracted {path} -> {dest}"); 0 }
                    Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
                }
            }
            None => { eprintln!("flarium-archive: extract needs an archive"); 2 }
        },
        Some("create") => match args.get(1) {
            Some(out) => match create(out, &args[2..]) {
                Ok(()) => { println!("created {out}"); 0 }
                Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
            },
            None => { eprintln!("flarium-archive: create needs an output path and inputs"); 2 }
        },
        Some(other) => { eprintln!("flarium-archive: unknown command: {other}"); usage(); 2 }
    };
    if code != 0 { std::process::exit(code); }
}

fn exit(code: i32) -> ! { std::process::exit(code) }
