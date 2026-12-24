//! flarium-shot -- Flair Shot, screenshots on FlairiumOS.
//! Captures X11 directly over the X11 wire protocol and Wayland through the
//! xdg-desktop-portal Screenshot API (D-Bus). Std-only Rust + QML window.
mod annotate;
mod clean;
mod compare;
mod crop;
mod discard;
mod flip;
mod frame;
mod grid;
mod png;
mod redact;
mod resize;
mod rotate;
mod sheet;
mod portal;
mod x11;
use std::env;
use std::fs;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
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

fn ensure_parent(path: &PathBuf) -> Result<(), std::io::Error> {
    if let Some(p) = path.parent() { fs::create_dir_all(p)?; }
    Ok(())
}

/// Visible Shot timer: count down on stderr (stdout stays the output
/// path), one line per second, so Alyshia can set up the scene and
/// know exactly when the shutter fires. FLARIUM_SHOT_COUNTDOWN=0
/// silences it for scripts; the wait itself never changes.
fn countdown(secs: u64) {
    let quiet = env::var("FLARIUM_SHOT_COUNTDOWN").map(|v| v == "0").unwrap_or(false);
    let mut left = secs;
    while left > 0 {
        if !quiet {
            eprintln!("flarium-shot: capturing in {left}…");
        }
        thread::sleep(Duration::from_secs(1));
        left -= 1;
    }
    if secs > 0 && !quiet {
        eprintln!("flarium-shot: capturing now");
    }
}

/// Parse a timer length: whole seconds, 0..=60. A longer or fractional
/// wait is refused by name instead of silently hanging the shutter.
fn parse_timer(arg: &str) -> Result<u64, String> {
    match arg.parse::<u64>() {
        Ok(secs) if secs <= 60 => Ok(secs),
        Ok(secs) => Err(format!(
            "timer is {secs}s; the longest Shot timer is 60s")),
        Err(_) => Err(format!(
            "timer must be whole seconds 0-60, not '{arg}'")),
    }
}

fn capture(mode: &str, out: &PathBuf) -> i32 {
    ensure_parent(out).ok();
    let result: Result<(), String> = match mode {
        // Wayland: xdg-desktop-portal Screenshot. "full" takes the screen
        // directly; "window" and "region" let the portal's picker choose.
        // X11: Flair Shot's own protocol capture.
        "full" => {
            if on_wayland() {
                portal::capture(out, false)
            } else {
                x11::capture_full(out)
            }
        }
        "window" => {
            if on_wayland() {
                portal::capture(out, true)
            } else {
                x11::capture_window(out)
            }
        }
        "region" => {
            if on_wayland() {
                portal::capture(out, true)
            } else {
                x11::capture_region(out)
            }
        }
        "delayed" => {
            countdown(3);
            if on_wayland() {
                portal::capture(out, false)
            } else {
                x11::capture_full(out)
            }
        }
        // Window delay presets (0/3/5/10s chips) arrive as
        // "delayed:<secs>", already validated by the action layer.
        _ if mode.starts_with("delayed:") => {
            let secs: u64 = mode["delayed:".len()..].parse().unwrap_or(3);
            countdown(secs);
            if on_wayland() {
                portal::capture(out, false)
            } else {
                x11::capture_full(out)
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
       flarium-shot delayed [secs] [out.png]   (visible countdown, 0-60s)\n\
       flarium-shot timer <secs> [out.png]\n\
       flarium-shot list\n\
       flarium-shot discard <file> [--json]\n\
       flarium-shot redact <in.png> <x,y,w,h> [out.png]\n\
       flarium-shot annotate <in.png> <x1,y1,x2,y2> [out.png]\n\
       flarium-shot crop <in.png> <x,y,w,h> [out.png]\n\
       flarium-shot crop-ratio <in.png> <W:H|thumbnail|square|portrait|story> [out.png] [--anchor center|left|right|top|bottom]\n\
       flarium-shot frame <in.png> [pad] [out.png]\n\
       flarium-shot grid <in.png> [out.png]\n\
       flarium-shot rotate <in.png> <90|180|270> [out.png]\n\
       flarium-shot flip <in.png> <horizontal|vertical> [out.png]\n\
       flarium-shot compare <before.png> <after.png> [out.png]\n\
       flarium-shot sheet <in.png> <in.png>... [--cols <n>] [--cell <px>] [--out <out.png>]\n\
       flarium-shot resize <in.png> <width|WxH> [out.png] [--allow-larger] [--json]\n\
       flarium-shot clean <in.png> [out.png] [--json]   (strip metadata before sharing)\n\
       flarium-shot --version\n\
X11 region: drag on the screen, or set FLARIUM_SHOT_REGION=x,y,w,h.\n\
Wayland: uses the xdg-desktop-portal Screenshot dialog.");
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

// Parse `"boxes": [[x,y,w,h], ...]` from the window action JSON.
fn json_boxes(raw: &str, key: &str) -> Result<Vec<(u32, u32, u32, u32)>, String> {
    let needle = format!("\"{}\"", key);
    let mut i = raw.find(&needle).ok_or_else(|| format!("missing {key}"))? + needle.len();
    let b = raw.as_bytes();
    let skip = |i: &mut usize| {
        while *i < b.len() && (b[*i] as char).is_ascii_whitespace() { *i += 1; }
    };
    skip(&mut i);
    if i >= b.len() || b[i] != b':' { return Err("boxes must be an array of [x,y,w,h]".into()); }
    i += 1; skip(&mut i);
    if i >= b.len() || b[i] != b'[' { return Err("boxes must be an array of [x,y,w,h]".into()); }
    i += 1;
    let mut out = Vec::new();
    loop {
        skip(&mut i);
        if i >= b.len() { return Err("boxes array does not end".into()); }
        if b[i] == b']' { break; }
        if b[i] != b'[' { return Err("each box must be [x,y,w,h]".into()); }
        i += 1;
        let mut vals = [0u32; 4];
        for (k, slot) in vals.iter_mut().enumerate() {
            skip(&mut i);
            let start = i;
            while i < b.len() && b[i].is_ascii_digit() { i += 1; }
            if start == i { return Err("each box must be [x,y,w,h] numbers".into()); }
            *slot = raw[start..i].parse::<u32>().map_err(|_| "box number out of range".to_string())?;
            skip(&mut i);
            if k < 3 {
                if i >= b.len() || b[i] != b',' { return Err("each box must be [x,y,w,h]".into()); }
                i += 1;
            }
        }
        if i >= b.len() || b[i] != b']' { return Err("each box must be [x,y,w,h]".into()); }
        i += 1;
        out.push((vals[0], vals[1], vals[2], vals[3]));
        skip(&mut i);
        if i < b.len() && b[i] == b',' { i += 1; continue; }
        if i < b.len() && b[i] == b']' { break; }
        return Err("boxes array is malformed".into());
    }
    Ok(out)
}

// Parse `"inputs": ["path", ...]` from the window action JSON.
fn json_strings(raw: &str, key: &str) -> Result<Vec<String>, String> {
    let needle = format!("\"{}\"", key);
    let mut i = raw.find(&needle).ok_or_else(|| format!("missing {key}"))? + needle.len();
    let b = raw.as_bytes();
    let skip = |i: &mut usize| {
        while *i < b.len() && (b[*i] as char).is_ascii_whitespace() { *i += 1; }
    };
    skip(&mut i);
    if i >= b.len() || b[i] != b':' { return Err(format!("{key} must be an array of paths")); }
    i += 1; skip(&mut i);
    if i >= b.len() || b[i] != b'[' { return Err(format!("{key} must be an array of paths")); }
    i += 1;
    let mut out = Vec::new();
    loop {
        skip(&mut i);
        if i >= b.len() { return Err(format!("{key} array does not end")); }
        if b[i] == b']' { break; }
        if b[i] != b'"' { return Err(format!("{key} must be an array of paths")); }
        i += 1;
        let mut s = String::new();
        let mut closed = false;
        while i < b.len() {
            let c = raw[i..].chars().next().unwrap();
            i += c.len_utf8();
            match c {
                '"' => { closed = true; break; }
                '\\' => {
                    if i >= b.len() { break; }
                    let e = raw[i..].chars().next().unwrap();
                    i += e.len_utf8();
                    match e {
                        'n' => s.push('\n'), 'r' => s.push('\r'), 't' => s.push('\t'),
                        '"' => s.push('"'), '\\' => s.push('\\'), '/' => s.push('/'),
                        other => s.push(other),
                    }
                }
                c => s.push(c),
            }
        }
        if !closed { return Err(format!("{key} has an unterminated path")); }
        out.push(s);
        skip(&mut i);
        if i < b.len() && b[i] == b',' { i += 1; continue; }
        if i < b.len() && b[i] == b']' { break; }
        return Err(format!("{key} array is malformed"));
    }
    Ok(out)
}

// Parse an optional whole-number field such as `"cols": 2`.
fn json_uint_opt(raw: &str, key: &str) -> Result<Option<u32>, String> {
    let needle = format!("\"{}\"", key);
    let Some(pos) = raw.find(&needle) else { return Ok(None); };
    let b = raw.as_bytes();
    let mut i = pos + needle.len();
    while i < b.len() && (b[i] as char).is_ascii_whitespace() { i += 1; }
    if i >= b.len() || b[i] != b':' {
        return Err(format!("flarium-shot: --{key} must be a whole number"));
    }
    i += 1;
    while i < b.len() && (b[i] as char).is_ascii_whitespace() { i += 1; }
    let start = i;
    while i < b.len() && b[i].is_ascii_digit() { i += 1; }
    if start == i {
        return Err(format!("flarium-shot: --{key} must be a whole number"));
    }
    let mut j = i;
    while j < b.len() && (b[j] as char).is_ascii_whitespace() { j += 1; }
    if j < b.len() && b[j] != b',' && b[j] != b'}' {
        return Err(format!("flarium-shot: --{key} must be a whole number, not {}", &raw[start..j]));
    }
    let s = &raw[start..i];
    s.parse::<u32>().map(Some)
        .map_err(|_| format!("flarium-shot: --{key} must be a whole number, not {s}"))
}

// Parse `"delay": <secs>` from the window action JSON. Absent means
// the old 3s default; present-but-wrong (fractional, negative, a
// string, over 60) is refused by name, never silently defaulted —
// the window only ever sends the 0/3/5/10 presets.
fn json_delay(raw: &str) -> Result<Option<u64>, String> {
    let needle = "\"delay\"";
    let Some(pos) = raw.find(needle) else { return Ok(None) };
    let b = raw.as_bytes();
    let mut i = pos + needle.len();
    while i < b.len() && (b[i] as char).is_ascii_whitespace() { i += 1; }
    if i >= b.len() || b[i] != b':' {
        return Err("delay must be whole seconds 0-60".into());
    }
    i += 1;
    while i < b.len() && (b[i] as char).is_ascii_whitespace() { i += 1; }
    let start = i;
    while i < b.len() && (b[i].is_ascii_digit() || b[i] == b'-' || b[i] == b'.') {
        i += 1;
    }
    if start == i {
        return Err("delay must be whole seconds 0-60".into());
    }
    parse_timer(&raw[start..i]).map(Some)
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

fn shots_json(opened: Option<&Path>) -> String {
    let mut files = recent();
    if let Some(p) = opened {
        if p.is_file() {
            let cp = fs::canonicalize(p).unwrap_or_else(|_| p.to_path_buf());
            let listed = files.iter().any(|f| {
                fs::canonicalize(f).unwrap_or_else(|_| f.clone()) == cp
            });
            if !listed { files.insert(0, p.to_path_buf()); }
        }
    }
    let mut s = String::from("[");
    for (i, p) in files.iter().take(24).enumerate() {
        if i > 0 { s.push(','); }
        let name = p.file_name().and_then(|n| n.to_str()).unwrap_or("shot.png");
        let hint = match clean::metadata_hint(p) {
            Some(n) => n.to_string(),
            None => "null".to_string(),
        };
        s.push_str(&format!("{{\"name\":{},\"path\":{},\"metadataChunks\":{}}}", json_escape(name), json_escape(&p.display().to_string()), hint));
    }
    s.push(']');
    s
}

fn data_json(port: u16, token: &str, opened: Option<&Path>) -> String {
    format!(
        "{{\"shots\":{},\"dir\":{},\"bridgePort\":{},\"bridgeToken\":{}}}",
        shots_json(opened),
        json_escape(&shot_dir().display().to_string()),
        port,
        json_escape(token),
    )
}

// The window may only redact a real file in the shots directory or a file the
// window was opened with.
fn allowed_input(input: &Path, opened: Option<&Path>) -> Result<PathBuf, String> {
    let meta = fs::metadata(input)
        .map_err(|_| format!("input is not a readable file: {}", input.display()))?;
    if !meta.is_file() {
        return Err(format!("input is not a regular file: {}", input.display()));
    }
    let canon = fs::canonicalize(input)
        .map_err(|e| format!("cannot resolve {}: {e}", input.display()))?;
    let in_dir = fs::canonicalize(shot_dir())
        .map(|d| canon.starts_with(&d))
        .unwrap_or(false);
    let opened_match = opened
        .and_then(|p| fs::canonicalize(p).ok())
        .map(|c| c == canon)
        .unwrap_or(false);
    if !in_dir && !opened_match {
        return Err(format!(
            "input {} is not in the shots directory or opened with the window",
            input.display()
        ));
    }
    Ok(canon)
}

// One action from the window or `--action`. Returns the reply JSON and an exit
// code for the CLI action hook.
fn action_response(raw: &str, opened: Option<&Path>) -> (String, i32) {
    let action = json_field(raw, "action").unwrap_or_default();
    let (ok, message, output) = match action.as_str() {
        "capture" | "delayed" | "full" | "window" | "region" => {
            let mode = if action == "capture" {
                json_field(raw, "mode").unwrap_or_else(|| "full".into())
            } else { action.clone() };
            // The window's delay presets ride along as "delay";
            // a bad value refuses the capture instead of guessing.
            let mode = if mode == "delayed" {
                match json_delay(raw) {
                    Ok(Some(secs)) => format!("delayed:{secs}"),
                    Ok(None) => mode,
                    Err(e) => {
                        let json = format!(
                            "{{\"ok\":false,\"message\":{},\"output\":\"\",\"shots\":{},\"dir\":{}}}",
                            json_escape(&format!("flarium-shot: {e}")),
                            shots_json(opened),
                            json_escape(&shot_dir().display().to_string()),
                        );
                        return (json, 2);
                    }
                }
            } else { mode };
            let out = default_out();
            let code = capture(&mode, &out);
            if code == 0 {
                (true, format!("captured {}", out.display()), out.display().to_string())
            } else {
                (false, format!("capture failed: {mode}"), String::new())
            }
        }
        "redact" => {
            let input = json_field(raw, "input").unwrap_or_default();
            if input.is_empty() {
                (false, "flarium-shot: redact needs an input path".into(), String::new())
            } else {
                match json_boxes(raw, "boxes") {
                    Err(e) => (false, format!("flarium-shot: {e}"), String::new()),
                    Ok(boxes) => {
                        let path = Path::new(&input);
                        match allowed_input(path, opened) {
                            Err(e) => (false, format!("flarium-shot: {e}"), String::new()),
                            Ok(_) => {
                                let out = redact::default_redacted_out(path);
                                match redact::redact_boxes(path, &boxes, &out) {
                                    Ok(()) => (
                                        true,
                                        format!(
                                            "redacted {} box{} -> {} (original untouched)",
                                            boxes.len(),
                                            if boxes.len() == 1 { "" } else { "es" },
                                            out.display()
                                        ),
                                        out.display().to_string(),
                                    ),
                                    Err(e) => (false, format!("flarium-shot: {e}"), String::new()),
                                }
                            }
                        }
                    }
                }
            }
        }
        "sheet" => {
            let built = (|| -> Result<sheet::SheetDone, (i32, String)> {
                let raw_inputs = json_strings(raw, "inputs")
                    .map_err(|e| (2, format!("flarium-shot: {e}")))?;
                let inputs: Vec<PathBuf> = raw_inputs.into_iter().map(PathBuf::from).collect();
                for p in &inputs {
                    if let Err(e) = allowed_input(p, opened) {
                        return Err((2, format!("flarium-shot: {e}")));
                    }
                }
                let cols = json_uint_opt(raw, "cols").map_err(|e| (2, e))?;
                let cell = json_uint_opt(raw, "cell").map_err(|e| (2, e))?.unwrap_or(320);
                let out = json_field(raw, "out").filter(|s| !s.is_empty()).map(PathBuf::from);
                sheet::build_sheet(&inputs, cols, cell, out)
            })();
            return match built {
                Ok(done) => {
                    let map_json = format!("[{}]", done.map.iter()
                        .map(|l| json_escape(l)).collect::<Vec<_>>().join(","));
                    let json = format!(
                        "{{\"ok\":true,\"message\":{},\"output\":{},\"shots\":{},\"dir\":{},\"map\":{}}}",
                        json_escape(&done.message),
                        json_escape(&done.out.display().to_string()),
                        shots_json(opened),
                        json_escape(&shot_dir().display().to_string()),
                        map_json,
                    );
                    (json, 0)
                }
                Err((code, msg)) => {
                    let json = format!(
                        "{{\"ok\":false,\"message\":{},\"output\":\"\",\"shots\":{},\"dir\":{},\"map\":[]}}",
                        json_escape(&msg),
                        shots_json(opened),
                        json_escape(&shot_dir().display().to_string()),
                    );
                    (json, code)
                }
            };
        }
        "discard" => {
            let input = json_field(raw, "input").unwrap_or_default();
            if input.is_empty() {
                let json = format!(
                    "{{\"ok\":false,\"message\":{},\"output\":\"\",\"shots\":{},\"dir\":{},\"trashed\":\"\",\"trashinfo\":\"\"}}",
                    json_escape("flarium-shot: discard needs an input path"),
                    shots_json(opened),
                    json_escape(&shot_dir().display().to_string()),
                );
                return (json, 2);
            }
            return match discard::discard_shot(Path::new(&input)) {
                Ok(done) => {
                    let msg = format!(
                        "discarded {} -> trash {} (info {})",
                        done.source.display(), done.trashed.display(), done.trashinfo.display()
                    );
                    let json = format!(
                        "{{\"ok\":true,\"message\":{},\"output\":{},\"trashed\":{},\"trashinfo\":{},\"shots\":{},\"dir\":{}}}",
                        json_escape(&msg),
                        json_escape(&done.trashed.display().to_string()),
                        json_escape(&done.trashed.display().to_string()),
                        json_escape(&done.trashinfo.display().to_string()),
                        shots_json(opened),
                        json_escape(&shot_dir().display().to_string()),
                    );
                    (json, 0)
                }
                Err((code, msg)) => {
                    let json = format!(
                        "{{\"ok\":false,\"message\":{},\"output\":\"\",\"trashed\":\"\",\"trashinfo\":\"\",\"shots\":{},\"dir\":{}}}",
                        json_escape(&msg),
                        shots_json(opened),
                        json_escape(&shot_dir().display().to_string()),
                    );
                    (json, code)
                }
            };
        }
        "clean" => {
            let input = json_field(raw, "input").unwrap_or_default();
            if input.is_empty() {
                (false, "flarium-shot: clean needs an input path".into(), String::new())
            } else {
                let path = Path::new(&input);
                match allowed_input(path, opened) {
                    Err(e) => (false, format!("flarium-shot: {e}"), String::new()),
                    Ok(_) => match clean::clean_to_default(path) {
                        Ok(done) => {
                            let total: usize = done.removed.values().sum();
                            let message = if total == 0 {
                                format!("already clean: no metadata chunks -> {} (original untouched)", done.out.display())
                            } else {
                                let kinds: Vec<String> = done.removed.iter()
                                    .map(|(k, n)| format!("{k} x{n}")).collect();
                                format!(
                                    "cleaned {} metadata chunk{} ({}, {} bytes) -> {} (pixels unchanged, original untouched)",
                                    total,
                                    if total == 1 { "" } else { "s" },
                                    kinds.join(", "),
                                    done.removed_bytes,
                                    done.out.display()
                                )
                            };
                            (true, message, done.out.display().to_string())
                        }
                        Err(e) => (false, format!("flarium-shot: {e}"), String::new()),
                    },
                }
            }
        }
        "refresh" => (true, "Shots refreshed.".into(), String::new()),
        other => (false, format!("flarium-shot: unknown action: {other}"), String::new()),
    };
    let json = format!(
        "{{\"ok\":{},\"message\":{},\"output\":{},\"shots\":{},\"dir\":{}}}",
        if ok { "true" } else { "false" },
        json_escape(&message),
        json_escape(&output),
        shots_json(opened),
        json_escape(&shot_dir().display().to_string()),
    );
    (json, if ok { 0 } else { 2 })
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

fn serve_client(mut stream: TcpStream, token: &str, opened: Option<&Path>) {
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
    let (response, _) = action_response(&body, opened);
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
        let nanos = SystemTime::now().duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos()).unwrap_or(0);
        out = format!("{:032x}", nanos ^ (std::process::id() as u128));
    }
    out
}

fn open_window(opened: Option<PathBuf>) -> i32 {
    if let Some(p) = &opened {
        if !p.is_file() {
            eprintln!("flarium-shot: {} is not a readable file", p.display());
            return 1;
        }
    }
    let Some(src) = qml_path() else { eprintln!("flarium-shot: QML window file not found"); return 1; };
    let template = match fs::read_to_string(&src) {
        Ok(t) => t, Err(e) => { eprintln!("flarium-shot: cannot read {}: {e}", src.display()); return 1; }
    };
    if !template.contains("@FLARIUM_DATA@") {
        eprintln!("flarium-shot: {} has no @FLARIUM_DATA@", src.display()); return 1;
    }
    let listener = match TcpListener::bind("127.0.0.1:0") {
        Ok(l) => l,
        Err(e) => { eprintln!("flarium-shot: cannot bind local bridge: {e}"); return 1; }
    };
    let port = match listener.local_addr() {
        Ok(a) => a.port(),
        Err(e) => { eprintln!("flarium-shot: cannot read bridge address: {e}"); return 1; }
    };
    let token = make_token();
    let qml = template.replace("@FLARIUM_DATA@", &data_json(port, &token, opened.as_deref()));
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

    let stop = Arc::new(AtomicBool::new(false));
    let stop_thread = stop.clone();
    let token_thread = token.clone();
    let opened_thread = opened.clone();
    let server = thread::spawn(move || {
        let _ = listener.set_nonblocking(true);
        while !stop_thread.load(Ordering::Relaxed) {
            match listener.accept() {
                Ok((stream, _)) => {
                    let _ = stream.set_nonblocking(false);
                    serve_client(stream, &token_thread, opened_thread.as_deref());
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
            eprintln!("flarium-shot: cannot start plasmawindowed: {e}");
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
        Err(e) => { eprintln!("flarium-shot: plasmawindowed failed: {e}"); 1 }
    }
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    let code = match args.first().map(|s| s.as_str()) {
        None => open_window(None),
        Some("--window") => open_window(args.get(1).map(PathBuf::from)),
        Some("--action") => match args.get(1) {
            Some(raw) => {
                let opened = env::var("FLARIUM_SHOT_OPENED").ok().map(PathBuf::from);
                let (json, code) = action_response(raw, opened.as_deref());
                println!("{json}");
                code
            }
            None => { eprintln!("usage: flarium-shot --action <json>"); 2 }
        },
        Some("--version") | Some("-V") => { println!("{APP} {VERSION}"); 0 }
        Some("--help") | Some("-h") | Some("help") => { usage(); 0 }
        Some("full") | Some("window") | Some("region") => {
            let mode = args[0].as_str();
            let out = args.get(1).map(PathBuf::from).unwrap_or_else(default_out);
            capture(mode, &out)
        }
        Some("delayed") | Some("timer") => {
            // `delayed [secs] [out.png]` keeps its old shape (a
            // non-numeric first argument is the output path, 3s
            // default); `timer <secs> [out.png]` requires the length.
            // A number-like but invalid length (-1, 2.5, 61) is
            // refused, never treated as a filename or a long hang.
            let (secs, idx) = match args.get(1) {
                Some(a) => {
                    let number_like = a.chars().next()
                        .map(|c| c.is_ascii_digit() || c == '-')
                        .unwrap_or(false);
                    if number_like {
                        match parse_timer(a) {
                            Ok(secs) => (secs, 2),
                            Err(e) => {
                                eprintln!("flarium-shot: {e}");
                                std::process::exit(2);
                            }
                        }
                    } else if args[0] == "timer" {
                        eprintln!("usage: flarium-shot timer <secs> [out.png]");
                        std::process::exit(2);
                    } else {
                        (3, 1)
                    }
                }
                None if args[0] == "timer" => {
                    eprintln!("usage: flarium-shot timer <secs> [out.png]");
                    std::process::exit(2);
                }
                None => (3, 1),
            };
            countdown(secs);
            let out = args.get(idx).map(PathBuf::from).unwrap_or_else(default_out);
            capture("full", &out)
        }
        Some("redact") => match (args.get(1), args.get(2)) {
            (Some(input), Some(region)) => redact::cmd_redact(
                std::path::Path::new(input), region, args.get(3).map(PathBuf::from)),
            _ => { eprintln!("usage: flarium-shot redact <in.png> <x,y,w,h> [out.png]"); 2 }
        },
        Some("annotate") => match (args.get(1), args.get(2)) {
            (Some(input), Some(arrow)) => annotate::cmd_annotate(
                std::path::Path::new(input), arrow, args.get(3).map(PathBuf::from)),
            _ => { eprintln!("usage: flarium-shot annotate <in.png> <x1,y1,x2,y2> [out.png]"); 2 }
        },
        Some("crop") => match (args.get(1), args.get(2)) {
            (Some(input), Some(region)) => crop::cmd_crop(
                std::path::Path::new(input), region, args.get(3).map(PathBuf::from)),
            _ => { eprintln!("usage: flarium-shot crop <in.png> <x,y,w,h> [out.png]"); 2 }
        },
        Some("crop-ratio") => crop::cmd_crop_ratio(&args[1..]),
        Some("frame") => match args.get(1) {
            Some(input) => frame::cmd_frame(
                std::path::Path::new(input), args.get(2).map(|s| s.as_str()),
                args.get(3).map(PathBuf::from)),
            None => { eprintln!("usage: flarium-shot frame <in.png> [pad] [out.png]"); 2 }
        },
        Some("grid") => match args.get(1) {
            Some(input) => grid::cmd_grid(
                std::path::Path::new(input), args.get(2).map(PathBuf::from)),
            None => { eprintln!("usage: flarium-shot grid <in.png> [out.png]"); 2 }
        },
        Some("rotate") => match (args.get(1), args.get(2)) {
            (Some(input), Some(turn)) => rotate::cmd_rotate(
                std::path::Path::new(input), turn, args.get(3).map(PathBuf::from)),
            _ => { eprintln!("usage: flarium-shot rotate <in.png> <90|180|270> [out.png]"); 2 }
        },
        Some("flip") => match (args.get(1), args.get(2)) {
            (Some(input), Some(axis)) => flip::cmd_flip(
                std::path::Path::new(input), axis, args.get(3).map(PathBuf::from)),
            _ => { eprintln!("usage: flarium-shot flip <in.png> <horizontal|vertical> [out.png]"); 2 }
        },
        Some("compare") => match (args.get(1), args.get(2)) {
            (Some(before), Some(after)) => compare::cmd_compare(
                std::path::Path::new(before), std::path::Path::new(after),
                args.get(3).map(PathBuf::from)),
            _ => { eprintln!("usage: flarium-shot compare <before.png> <after.png> [out.png]"); 2 }
        },
        Some("sheet") => sheet::cmd_sheet(&args[1..]),
        Some("resize") => resize::cmd_resize(&args[1..]),
        Some("clean") => clean::cmd_clean(&args[1..]),
        Some("list") => {
            for p in recent() { println!("{}", p.display()); }
            println!("Note: list shows only shots still in the folder.");
            0
        }
        Some("discard") => {
            let mut json = false;
            let mut file: Option<&str> = None;
            let mut bad: Option<&str> = None;
            for a in &args[1..] {
                if a == "--json" { json = true; }
                else if a.starts_with("--") { bad = Some(a); }
                else if file.is_none() { file = Some(a); }
                else { bad = Some(a); }
            }
            match (bad, file) {
                (None, Some(f)) => discard::cmd_discard(Path::new(f), json),
                _ => { eprintln!("usage: flarium-shot discard <file> [--json]"); 2 }
            }
        }
        Some(other) => { eprintln!("flarium-shot: unknown command: {other}"); usage(); 2 }
    };
    if code != 0 { std::process::exit(code); }
}
