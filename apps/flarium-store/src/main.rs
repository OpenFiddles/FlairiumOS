//! flarium-store -- Flair Store, the AirCake frontend.
//! Reads AirCake's cached index and installed database; installs and removes
//! through aircake. System changes are elevated with doas (the desktop user is
//! in wheel); the Store window asks for the password, keeps the window open
//! until the action ends, and shows the result or error text inside the window.
//! Std-only Rust, QML via plasmawindowed.
use std::collections::{HashMap, HashSet};
use std::env;
use std::fs::{self, File, OpenOptions};
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::os::fd::AsRawFd;
use std::os::unix::process::CommandExt;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::Duration;

mod details;

const VERSION: &str = "0.2.0";
const APP: &str = "flarium-store";
const PLUGIN: &str = "org.flarium.store";

// Linux pty ioctls (x86_64 and aarch64 share these values).
const TIOCSCTTY: u64 = 0x540E;
const TIOCGPTN: u64 = 0x80045430;
const TIOCSPTLCK: u64 = 0x40045431;

extern "C" {
    fn geteuid() -> u32;
    fn setsid() -> i32;
    fn ioctl(fd: i32, request: u64, ...) -> i32;
}

fn is_root() -> bool {
    unsafe { geteuid() == 0 }
}

#[derive(Debug, Clone)]
enum Json { Null, Bool(bool), Num(String), Str(String), Arr(Vec<Json>), Obj(Vec<(String, Json)>) }

impl Json {
    fn get(&self, key: &str) -> Option<&Json> {
        match self { Json::Obj(items) => items.iter().find(|(k, _)| k == key).map(|(_, v)| v), _ => None }
    }
    fn as_str(&self) -> Option<&str> {
        match self { Json::Str(s) => Some(s), _ => None }
    }
}

struct Parser<'a> { b: &'a [u8], i: usize }
impl<'a> Parser<'a> {
    fn parse(text: &'a str) -> Option<Json> {
        let mut p = Parser { b: text.as_bytes(), i: 0 };
        p.value()
    }
    fn ws(&mut self) { while self.i < self.b.len() && (self.b[self.i] as char).is_ascii_whitespace() { self.i += 1; } }
    fn value(&mut self) -> Option<Json> {
        self.ws();
        match *self.b.get(self.i)? {
            b'{' => self.object(),
            b'[' => self.array(),
            b'"' => self.string().map(Json::Str),
            b't' => { self.lit("true")?; Some(Json::Bool(true)) }
            b'f' => { self.lit("false")?; Some(Json::Bool(false)) }
            b'n' => { self.lit("null")?; Some(Json::Null) }
            _ => self.number(),
        }
    }
    fn lit(&mut self, word: &str) -> Option<()> {
        if self.b[self.i..].starts_with(word.as_bytes()) { self.i += word.len(); Some(()) } else { None }
    }
    fn object(&mut self) -> Option<Json> {
        self.i += 1;
        let mut items = Vec::new();
        loop {
            self.ws();
            if *self.b.get(self.i)? == b'}' { self.i += 1; break; }
            let key = self.string()?;
            self.ws();
            if *self.b.get(self.i)? != b':' { return None; }
            self.i += 1;
            let val = self.value()?;
            items.push((key, val));
            self.ws();
            match *self.b.get(self.i)? {
                b',' => self.i += 1,
                b'}' => { self.i += 1; break; }
                _ => return None,
            }
        }
        Some(Json::Obj(items))
    }
    fn array(&mut self) -> Option<Json> {
        self.i += 1;
        let mut items = Vec::new();
        loop {
            self.ws();
            if *self.b.get(self.i)? == b']' { self.i += 1; break; }
            items.push(self.value()?);
            self.ws();
            match *self.b.get(self.i)? {
                b',' => self.i += 1,
                b']' => { self.i += 1; break; }
                _ => return None,
            }
        }
        Some(Json::Arr(items))
    }
    fn hex4(&mut self) -> Option<u32> {
        let hex = std::str::from_utf8(self.b.get(self.i..self.i + 4)?).ok()?;
        self.i += 4;
        u32::from_str_radix(hex, 16).ok()
    }
    fn string(&mut self) -> Option<String> {
        if *self.b.get(self.i)? != b'"' { return None; }
        self.i += 1;
        let mut out = String::new();
        while self.i < self.b.len() {
            let c = self.b[self.i];
            match c {
                b'"' => { self.i += 1; return Some(out); }
                b'\\' => {
                    self.i += 1;
                    let e = *self.b.get(self.i)?; self.i += 1;
                    match e {
                        b'"' => out.push('"'), b'\\' => out.push('\\'), b'/' => out.push('/'),
                        b'n' => out.push('\n'), b'r' => out.push('\r'), b't' => out.push('\t'),
                        b'b' => out.push('\u{8}'), b'f' => out.push('\u{c}'),
                        b'u' => {
                            let v = self.hex4()?;
                            if (0xD800..=0xDBFF).contains(&v)
                                && self.b.get(self.i..self.i + 2) == Some(b"\\u") {
                                self.i += 2;
                                let low = self.hex4()?;
                                let joined = 0x10000 + ((v - 0xD800) << 10) + (low - 0xDC00);
                                out.push(char::from_u32(joined).unwrap_or('\u{fffd}'));
                            } else {
                                out.push(char::from_u32(v).unwrap_or('\u{fffd}'));
                            }
                        }
                        _ => return None,
                    }
                }
                c if c < 0x80 => { out.push(c as char); self.i += 1; }
                _ => {
                    let rest = std::str::from_utf8(&self.b[self.i..]).ok()?;
                    let ch = rest.chars().next()?;
                    out.push(ch);
                    self.i += ch.len_utf8();
                }
            }
        }
        None
    }
    fn number(&mut self) -> Option<Json> {
        let start = self.i;
        while self.i < self.b.len() && matches!(self.b[self.i], b'-' | b'+' | b'.' | b'e' | b'E' | b'0'..=b'9') { self.i += 1; }
        if self.i == start { return None; }
        Some(Json::Num(String::from_utf8_lossy(&self.b[start..self.i]).into_owned()))
    }
}

#[derive(Clone)]
struct Pkg {
    name: String,
    version: String,
    description: String,
    installed: bool,
    // Tri-state on purpose: Some(true) = permissions recorded and none of
    // them is network, so it works offline; Some(false) = a network
    // permission is recorded; None = no usable permissions recorded, so
    // the Store says nothing instead of guessing "offline".
    offline: Option<bool>,
    // Recorded sizes only: None means AirCake recorded nothing usable, so
    // the card shows no size instead of a guessed one.
    download_bytes: Option<i64>,
    unpacked_bytes: Option<i64>,
}

/// A recorded byte count: a non-negative whole number, as a JSON number or
/// a numeric string. Negative, fractional, boolean or junk values are
/// unknown, never rounded or clamped into a believable-looking size.
fn size_field(pkg: &Json, keys: &[&str]) -> Option<i64> {
    for key in keys {
        let n = match pkg.get(key) {
            Some(Json::Num(raw)) => raw.parse::<i64>().ok(),
            Some(Json::Str(raw)) => raw.trim().parse::<i64>().ok(),
            _ => None,
        };
        if let Some(n) = n {
            if n >= 0 { return Some(n); }
        }
    }
    None
}

fn human_size(bytes: i64) -> String {
    const UNITS: [&str; 5] = ["B", "KB", "MB", "GB", "TB"];
    let mut value = bytes as f64;
    let mut unit = 0;
    while value >= 1000.0 && unit < UNITS.len() - 1 { value /= 1000.0; unit += 1; }
    if unit == 0 { format!("{bytes} B") }
    else if value.fract() < 0.05 { format!("{value:.0} {}", UNITS[unit]) }
    else { format!("{value:.1} {}", UNITS[unit]) }
}

/// "12 MB download, 45 MB installed" — only the halves AirCake recorded;
/// empty when it recorded neither.
fn size_label(download: Option<i64>, unpacked: Option<i64>) -> String {
    let mut parts = Vec::new();
    if let Some(n) = download { parts.push(format!("{} download", human_size(n))); }
    if let Some(n) = unpacked { parts.push(format!("{} installed", human_size(n))); }
    parts.join(", ")
}

/// Read the offline verdict from a package's recorded permissions.
/// Accepts the list shape (`"permissions": ["files", "network"]`) and the
/// map shape (`"permissions": {"network": true}`). Anything else — absent,
/// wrong type, non-string entries, non-boolean values — is unknown.
fn offline_from_permissions(pkg: &Json) -> Option<bool> {
    fn is_network(name: &str) -> bool {
        let n = name.trim().to_ascii_lowercase();
        n == "network" || n == "net" || n == "internet"
            || n.starts_with("network.") || n.starts_with("net.")
    }
    match pkg.get("permissions")? {
        Json::Arr(items) => {
            let mut needs_network = false;
            for item in items {
                needs_network |= is_network(item.as_str()?);
            }
            Some(!needs_network)
        }
        Json::Obj(items) => {
            let mut needs_network = false;
            for (name, granted) in items {
                match granted {
                    Json::Bool(true) => needs_network |= is_network(name),
                    Json::Bool(false) => {}
                    _ => return None,
                }
            }
            Some(!needs_network)
        }
        _ => None,
    }
}

fn offline_label(offline: Option<bool>) -> &'static str {
    match offline {
        Some(true) => "works-offline",
        Some(false) => "needs-network",
        None => "",
    }
}

fn aircake_dir() -> PathBuf {
    PathBuf::from(env::var("FLARIUM_AIRCAKE_DIR").unwrap_or_else(|_| "/var/lib/aircake".into()))
}

fn load_json_file(path: &PathBuf) -> Option<Json> {
    let text = fs::read_to_string(path).ok()?;
    Parser::parse(&text)
}

fn package_map(json: &Json) -> Option<&Json> {
    if let Some(p) = json.get("packages") { Some(p) } else { match json { Json::Obj(_) => Some(json), _ => None } }
}

fn map_packages(map: &Json) -> Vec<(String, String, String, Option<bool>, Option<i64>, Option<i64>)> {
    let mut out = Vec::new();
    if let Json::Obj(items) = map {
        for (key, val) in items {
            let name = val.get("name").and_then(|v| v.as_str()).unwrap_or(key).to_string();
            let version = val.get("version").and_then(|v| v.as_str()).unwrap_or("0").to_string();
            let description = val.get("description").and_then(|v| v.as_str()).unwrap_or("").to_string();
            out.push((name, version, description, offline_from_permissions(val),
                size_field(val, &["download_bytes", "size"]),
                size_field(val, &["unpacked_bytes", "installed_bytes"])));
        }
    }
    out.sort_by(|a, b| a.0.cmp(&b.0));
    out
}

fn load_installed() -> Vec<(String, String, Option<bool>, Option<i64>, Option<i64>)> {
    let dir = aircake_dir();
    let Some(json) = load_json_file(&dir.join("db.json")) else { return Vec::new(); };
    let mut out = Vec::new();
    if let Some(map) = package_map(&json) {
        for (name, version, _, offline, dl, un) in map_packages(map) { out.push((name, version, offline, dl, un)); }
    }
    out
}

fn load_index() -> Option<Vec<(String, String, String, Option<bool>, Option<i64>, Option<i64>)>> {
    let dir = aircake_dir();
    let json = load_json_file(&dir.join("index-cache.json"))?;
    let map = package_map(&json)?;
    Some(map_packages(map))
}

fn packages() -> Vec<Pkg> {
    let installed: HashSet<String> = load_installed().into_iter().map(|(n, _, _, _, _)| n).collect();
    if let Some(index) = load_index() {
        return index.into_iter().map(|(name, version, description, offline, download_bytes, unpacked_bytes)| Pkg {
            installed: installed.contains(&name), name, version, description, offline,
            download_bytes, unpacked_bytes,
        }).collect();
    }
    load_installed().into_iter().map(|(name, version, offline, download_bytes, unpacked_bytes)| Pkg {
        installed: true, name, version, description: "installed package".into(), offline,
        download_bytes, unpacked_bytes,
    }).collect()
}

fn aircake_bin() -> String {
    env::var("FLARIUM_AIRCAKE_BIN").unwrap_or_else(|_| "aircake".into())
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
    let json = Parser::parse(raw)?;
    json.get(key).and_then(|v| v.as_str()).map(|s| s.to_string())
}

fn json_text(value: &Json) -> String {
    match value {
        Json::Null => "null".into(),
        Json::Bool(b) => if *b { "true".into() } else { "false".into() },
        Json::Num(n) => n.clone(),
        Json::Str(s) => json_escape(s),
        Json::Arr(items) => format!("[{}]", items.iter().map(json_text).collect::<Vec<_>>().join(",")),
        Json::Obj(items) => format!("{{{}}}", items.iter().map(|(k, v)| {
            format!("{}:{}", json_escape(k), json_text(v))
        }).collect::<Vec<_>>().join(",")),
    }
}

fn clip(text: &str, max: usize) -> String {
    if text.chars().count() <= max { text.to_string() }
    else { text.chars().take(max).collect::<String>() + "..." }
}

// Ember Receipts history for the Store window and the CLI. Both AirCake
// reads run as the desktop user (never through doas): record_receipt makes
// receipts.jsonl 0644 so the non-root Store can read it. A failed read is
// returned with the reason, never turned into an empty list.
struct History {
    receipts: Vec<Json>,
    chain_ok: bool,
    chain_message: String,
    chain_problems: Vec<String>,
    error: Option<String>,
}

impl History {
    fn json(&self) -> String {
        let receipts = self.receipts.iter().map(json_text).collect::<Vec<_>>().join(",");
        let problems = self.chain_problems.iter().map(|p| json_escape(p)).collect::<Vec<_>>().join(",");
        let error = self.error.as_ref().map(|e| json_escape(e)).unwrap_or_else(|| "null".into());
        format!("{{\"receipts\":[{}],\"chainOk\":{},\"chainMessage\":{},\"chainProblems\":[{}],\"error\":{}}}",
            receipts,
            if self.chain_ok { "true" } else { "false" },
            json_escape(&self.chain_message), problems, error)
    }
}

struct AirCakeRun { ok: bool, code: Option<i32>, stdout: String, stderr: String }

fn apply_aircake_dir_env(cmd: &mut Command) {
    // AIRCAKE_ROOT is AirCake's own root prefix; the Store reads db.json and
    // index-cache.json through FLARIUM_AIRCAKE_DIR. When the Store is pointed
    // at a scratch directory (proof, tests), point the aircake child at the
    // same tree so receipts come from the same place.
    if env::var_os("AIRCAKE_ROOT").is_none() {
        if let Ok(dir) = env::var("FLARIUM_AIRCAKE_DIR") {
            let trimmed = dir.trim_end_matches('/');
            if let Some(root) = trimmed.strip_suffix("/var/lib/aircake") {
                let root = if root.is_empty() { "/" } else { root };
                cmd.env("AIRCAKE_ROOT", root);
            }
        }
    }
}

fn run_aircake(args: &[&str]) -> Result<AirCakeRun, String> {
    let bin = aircake_bin();
    let mut cmd = Command::new(&bin);
    cmd.args(args);
    apply_aircake_dir_env(&mut cmd);
    match cmd.output() {
        Ok(out) => Ok(AirCakeRun {
            ok: out.status.success(),
            code: out.status.code(),
            stdout: String::from_utf8_lossy(&out.stdout).into_owned(),
            stderr: String::from_utf8_lossy(&out.stderr).into_owned(),
        }),
        Err(e) => Err(format!("cannot run {bin}: {e}")),
    }
}

fn command_error(label: &str, run: &AirCakeRun) -> String {
    let mut text = run.stderr.trim().to_string();
    if text.is_empty() { text = run.stdout.trim().to_string(); }
    if text.is_empty() {
        text = format!("{label} failed with exit {}",
            run.code.map(|c| c.to_string()).unwrap_or_else(|| "?".into()));
    }
    clip(&text, 2000)
}

fn verify_problems(text: &str) -> Vec<String> {
    let body = text.split_once("receipt chain broken: ")
        .map(|(_, rest)| rest).unwrap_or(text);
    let mut out = Vec::new();
    for part in body.split("; ") {
        let item = part.trim().trim_end_matches('.').to_string();
        let numbered = item.strip_prefix("receipt ").and_then(|s| s.chars().next())
            .map(|c| c.is_ascii_digit()).unwrap_or(false);
        if numbered { out.push(item); }
    }
    if out.is_empty() { out.push(text.trim().trim_end_matches('.').to_string()); }
    out
}

fn gather_history() -> History {
    let mut error: Option<String> = None;
    let mut receipts = Vec::new();
    match run_aircake(&["receipt", "--json", "-n", "0"]) {
        Ok(run) if run.ok => {
            let raw = run.stdout.trim();
            match Parser::parse(raw) {
                Some(Json::Arr(mut items)) => { items.reverse(); receipts = items; }
                _ => {
                    error = Some(format!("aircake receipt --json did not return a JSON list: {}",
                        clip(raw, 300)));
                }
            }
        }
        Ok(run) => { error = Some(command_error("aircake receipt --json", &run)); }
        Err(e) => { error = Some(e); }
    }
    let (mut chain_ok, mut chain_message, mut chain_problems) =
        match run_aircake(&["receipt", "--verify"]) {
        Ok(run) if run.ok => {
            let message = if run.stdout.trim().is_empty() {
                "receipt chain ok".to_string()
            } else { run.stdout.trim().to_string() };
            (true, message, Vec::new())
        }
        Ok(run) => {
            let message = command_error("aircake receipt --verify", &run);
            let problems = verify_problems(&message);
            (false, message, problems)
        }
        Err(e) => (false, e, Vec::new()),
    };
    // AirCake maps a PermissionError from reading a file to a generic "run as
    // root" message. Say the real reason in the window instead.
    let receipts_path = aircake_dir().join("receipts.jsonl");
    let read_error = if receipts_path.exists() {
        match fs::read(&receipts_path) {
            Err(e) => Some(format!("cannot read {}: {e}", receipts_path.display())),
            Ok(_) => None,
        }
    } else { None };
    if let Some(reason) = read_error {
        if error.is_some() { error = Some(reason.clone()); }
        if !chain_ok && chain_message.contains("Run as root") {
            chain_ok = false;
            chain_message = reason.clone();
            chain_problems = vec![reason];
        }
    }
    History { receipts, chain_ok, chain_message, chain_problems, error }
}

fn history_json() -> String {
    gather_history().json()
}

fn scalar_text(value: &Json) -> String {
    match value {
        Json::Null => "—".into(),
        Json::Str(s) => s.clone(),
        Json::Num(n) => n.clone(),
        Json::Bool(b) => if *b { "true".into() } else { "false".into() },
        _ => value_text(value),
    }
}

fn value_text(value: &Json) -> String {
    json_text(value)
}

fn format_epoch_utc(seconds: i64) -> String {
    let days = seconds.div_euclid(86400);
    let rem = seconds.rem_euclid(86400);
    let z = days + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y + 1 } else { y };
    format!("{:04}-{:02}-{:02} {:02}:{:02} UTC", y, m, d, rem / 3600, (rem % 3600) / 60)
}

fn history_cli(as_json: bool) -> i32 {
    let history = gather_history();
    if as_json {
        println!("{}", history.json());
        return if history.error.is_none() && history.chain_ok { 0 } else { 3 };
    }
    if history.chain_ok {
        println!("Chain: intact ({})", history.chain_message);
    } else {
        println!("Chain: UNTRUSTED - {}", history.chain_message);
        for problem in &history.chain_problems { println!("  broken: {problem}"); }
    }
    if let Some(error) = &history.error {
        println!("History read error: {error}");
    } else if history.receipts.is_empty() {
        println!("No Ember Receipts yet. Install or remove a package and a receipt is written.");
    }
    for entry in &history.receipts {
        let seq = entry.get("seq").map(scalar_text).unwrap_or_else(|| "?".into());
        let when = match entry.get("time") {
            Some(Json::Num(n)) => n.parse::<i64>().map(format_epoch_utc).unwrap_or_else(|_| n.clone()),
            Some(v) => scalar_text(v),
            None => "—".into(),
        };
        let action = entry.get("action").map(scalar_text).unwrap_or_else(|| "?".into());
        let package = entry.get("package").map(scalar_text).unwrap_or_else(|| "?".into());
        let from = entry.get("from").map(scalar_text).unwrap_or_else(|| "—".into());
        let to = entry.get("to").map(scalar_text).unwrap_or_else(|| "—".into());
        let reason = entry.get("reason").map(scalar_text).unwrap_or_else(|| "—".into());
        println!("#{seq} {when}  {action} {package}  {from} -> {to}  reason: {reason}");
    }
    if history.error.is_some() || !history.chain_ok { 3 } else { 0 }
}

// AirCake package names are lowercase letters, digits, '.', '_', '+' and '-'.
// The Store refuses anything else before it reaches a privileged helper.

// "New since last visit": a local snapshot of the index (name -> version)
// the owner last saw, kept in the user's state dir, never uploaded. A first
// visit records the snapshot and flags nothing (no flood of "new" badges);
// later visits name packages that appeared, changed version (direction is
// not claimed -- versions are not ordered here), or left the index.
fn store_state_dir() -> PathBuf {
    if let Ok(d) = env::var("FLARIUM_STORE_STATE_DIR") { return PathBuf::from(d); }
    if let Ok(x) = env::var("XDG_STATE_HOME") {
        if !x.is_empty() { return PathBuf::from(x).join("flarium-store"); }
    }
    let home = env::var("HOME").unwrap_or_else(|_| "/tmp".into());
    PathBuf::from(home).join(".local/state/flarium-store")
}

fn seen_snapshot_path() -> PathBuf { store_state_dir().join("seen-index.json") }

// Ok(map) = readable snapshot, Err(true) = file present but unreadable,
// Err(false) = no snapshot yet (first visit).
fn load_seen_snapshot() -> Result<HashMap<String, String>, bool> {
    let path = seen_snapshot_path();
    let text = match fs::read_to_string(&path) {
        Ok(t) => t,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Err(false),
        Err(_) => return Err(true),
    };
    let Some(json) = Parser::parse(&text) else { return Err(true) };
    let Some(map) = json.get("packages") else { return Err(true) };
    let Json::Obj(items) = map else { return Err(true) };
    let mut out = HashMap::new();
    for (name, version) in items {
        let Some(v) = version.as_str() else { return Err(true) };
        out.insert(name.clone(), v.to_string());
    }
    Ok(out)
}

fn save_seen_snapshot(current: &[(String, String)]) -> Result<(), String> {
    let dir = store_state_dir();
    fs::create_dir_all(&dir).map_err(|e| format!("cannot create {}: {e}", dir.display()))?;
    let entries = current.iter()
        .map(|(n, v)| format!("{}:{}", json_escape(n), json_escape(v)))
        .collect::<Vec<_>>().join(",");
    let body = format!("{{\"packages\":{{{entries}}}}}\n");
    let tmp = dir.join("seen-index.json.tmp");
    fs::write(&tmp, body).map_err(|e| format!("cannot write {}: {e}", tmp.display()))?;
    fs::rename(&tmp, seen_snapshot_path())
        .map_err(|e| format!("cannot save {}: {e}", seen_snapshot_path().display()))
}

fn new_cli(as_json: bool, peek: bool) -> i32 {
    let Some(index) = load_index() else {
        eprintln!("flarium-store: no cached index at {} (run: flarium-store update)",
            aircake_dir().join("index-cache.json").display());
        return 1;
    };
    let current: Vec<(String, String)> =
        index.into_iter().map(|(n, v, ..)| (n, v)).collect();
    let current_map: HashMap<&str, &str> =
        current.iter().map(|(n, v)| (n.as_str(), v.as_str())).collect();
    let (first_visit, snapshot_unreadable, seen) = match load_seen_snapshot() {
        Ok(map) => (false, false, map),
        Err(unreadable) => (true, unreadable, HashMap::new()),
    };
    let mut fresh: Vec<(&str, &str)> = Vec::new();
    let mut changed: Vec<(&str, &str, &str)> = Vec::new();
    let mut gone: Vec<&str> = Vec::new();
    if !first_visit {
        for (name, version) in &current {
            match seen.get(name) {
                None => fresh.push((name, version)),
                Some(old) if old != version => changed.push((name, old, version)),
                _ => {}
            }
        }
        for name in seen.keys() {
            if !current_map.contains_key(name.as_str()) { gone.push(name); }
        }
        gone.sort();
    }
    let mut marked = false;
    if !peek {
        match save_seen_snapshot(&current) {
            Ok(()) => marked = true,
            Err(e) => { eprintln!("flarium-store: {e}"); return 1; }
        }
    }
    if as_json {
        let fresh_json = fresh.iter()
            .map(|(n, v)| format!("{{\"name\":{},\"version\":{}}}", json_escape(n), json_escape(v)))
            .collect::<Vec<_>>().join(",");
        let changed_json = changed.iter()
            .map(|(n, from, to)| format!("{{\"name\":{},\"from\":{},\"to\":{}}}",
                json_escape(n), json_escape(from), json_escape(to)))
            .collect::<Vec<_>>().join(",");
        let gone_json = gone.iter().map(|n| json_escape(n)).collect::<Vec<_>>().join(",");
        println!("{{\"firstVisit\":{},\"snapshotUnreadable\":{},\"seenMarked\":{},\"new\":[{}],\"changed\":[{}],\"gone\":[{}]}}",
            first_visit, snapshot_unreadable, marked, fresh_json, changed_json, gone_json);
    } else if first_visit {
        if snapshot_unreadable {
            println!("The saved Store snapshot could not be read, so this visit starts fresh -- nothing is flagged new.");
        } else {
            println!("First Store visit on record -- nothing is flagged new yet.");
        }
        if marked { println!("Snapshot saved; next visit will show what changed."); }
    } else if fresh.is_empty() && changed.is_empty() && gone.is_empty() {
        println!("Nothing new since your last Store visit.");
    } else {
        for (name, version) in &fresh { println!("new\t{name}\t{version}"); }
        for (name, from, to) in &changed { println!("changed\t{name}\t{from} -> {to}"); }
        for name in &gone { println!("gone\t{name}"); }
    }
    0
}


// "Update-check honesty card": how old is the cached index, in plain
// words. This reads only the local index-cache.json timestamp and package
// count -- it never contacts the network, so it can say "checked 3 days
// ago" or "never checked", but never "you are up to date". Only a real
// `flarium-store update` can tell that. FLARIUM_STORE_NOW_EPOCH overrides
// "now" for tests, like the other FLARIUM_* scratch overrides.
fn freshness_now() -> u64 {
    if let Ok(raw) = env::var("FLARIUM_STORE_NOW_EPOCH") {
        if let Ok(n) = raw.parse::<u64>() { return n; }
    }
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs()).unwrap_or(0)
}

fn age_label(age: u64) -> String {
    if age < 60 { "less than a minute ago".into() }
    else if age < 3600 {
        let m = age / 60;
        format!("{m} minute{} ago", if m == 1 { "" } else { "s" })
    } else if age < 86400 {
        let h = age / 3600;
        format!("{h} hour{} ago", if h == 1 { "" } else { "s" })
    } else {
        let d = age / 86400;
        format!("{d} day{} ago", if d == 1 { "" } else { "s" })
    }
}

struct FreshnessReport {
    state: &'static str,
    freshness: &'static str,
    checked_at: Option<u64>,
    age: Option<u64>,
    count: Option<usize>,
    exit: i32,
}

// One report behind both `flarium-store freshness` and the window card,
// so the card and the CLI can never disagree about the cache age.
fn freshness_report() -> FreshnessReport {
    let path = aircake_dir().join("index-cache.json");
    let now = freshness_now();
    // state: never-checked | unreadable | cached
    // freshness: never | unknown | fresh (<=1d) | aging (<=7d) | stale
    let (state, freshness, checked_at, age, count, exit) = match fs::metadata(&path) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            ("never-checked", "never", None, None, None, 0)
        }
        Err(_) => ("unreadable", "unknown", None, None, None, 1),
        Ok(meta) => {
            let mtime = meta.modified().ok()
                .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
                .map(|d| d.as_secs());
            let age = mtime.and_then(|m| now.checked_sub(m));
            let count = load_json_file(&path)
                .and_then(|json| package_map(&json).cloned())
                .and_then(|map| match map {
                    Json::Obj(items) => Some(items.len()),
                    _ => None,
                });
            match count {
                Some(n) => {
                    let band = match age {
                        None => "unknown",
                        Some(a) if a <= 86400 => "fresh",
                        Some(a) if a <= 7 * 86400 => "aging",
                        Some(_) => "stale",
                    };
                    ("cached", band, mtime, age, Some(n), 0)
                }
                None => ("unreadable", "unknown", mtime, age, None, 1),
            }
        }
    };
    FreshnessReport { state, freshness, checked_at, age, count, exit }
}

fn freshness_headline(report: &FreshnessReport) -> String {
    match report.state {
        "never-checked" => "Never checked for updates".into(),
        "unreadable" => "Update check unknown".into(),
        _ => match report.age {
            Some(a) => format!("Package index checked {}", age_label(a)),
            None => "Package index age unknown".into(),
        },
    }
}

fn freshness_detail(report: &FreshnessReport) -> String {
    let honesty = "This card only reads the local cache; it does not contact the network and cannot say whether packages are up to date.";
    match report.state {
        "never-checked" => format!("No cached package index yet. Press Fetch Index to check. {honesty}"),
        "unreadable" => format!("A cached package index is present but could not be read. Press Fetch Index to check again. {honesty}"),
        _ => {
            let mut detail = match report.count {
                Some(n) => format!("{n} package{} in the cached index \u{b7} {}.",
                    if n == 1 { "" } else { "s" }, report.freshness),
                None => "Cached package index present.".into(),
            };
            if report.freshness == "stale" {
                detail.push_str(" Over a week old \u{2014} press Fetch Index.");
            }
            if report.age.is_none() {
                detail.push_str(" Its timestamp is in the future.");
            }
            format!("{detail} {honesty}")
        }
    }
}

// Window bridge view: the CLI fields plus the plain headline/detail the
// card shows verbatim. upToDate stays null here too.
fn freshness_view_json() -> String {
    let report = freshness_report();
    let num = |v: Option<u64>| v.map(|n| n.to_string()).unwrap_or_else(|| "null".into());
    format!("{{\"state\":{},\"freshness\":{},\"checkedAtEpoch\":{},\"ageSeconds\":{},\"packageCount\":{},\"upToDate\":null,\"headline\":{},\"detail\":{}}}",
        json_escape(report.state), json_escape(report.freshness),
        num(report.checked_at), num(report.age),
        report.count.map(|n| n.to_string()).unwrap_or_else(|| "null".into()),
        json_escape(&freshness_headline(&report)),
        json_escape(&freshness_detail(&report)))
}

fn freshness_cli(args: &[String]) -> i32 {
    let mut as_json = false;
    for arg in args {
        match arg.as_str() {
            "--json" => as_json = true,
            other => {
                eprintln!("flarium-store: unknown freshness option: {other}");
                return 2;
            }
        }
    }
    let report = freshness_report();
    let (state, freshness, checked_at, age, count, exit) =
        (report.state, report.freshness, report.checked_at, report.age, report.count, report.exit);
    if as_json {
        let num = |v: Option<u64>| v.map(|n| n.to_string()).unwrap_or_else(|| "null".into());
        println!("{{\"state\":{},\"freshness\":{},\"checkedAtEpoch\":{},\"ageSeconds\":{},\"packageCount\":{},\"upToDate\":null}}",
            json_escape(state), json_escape(freshness), num(checked_at), num(age),
            count.map(|n| n.to_string()).unwrap_or_else(|| "null".into()));
        return exit;
    }
    match state {
        "never-checked" => {
            println!("Never checked for updates on this record: no cached package index yet.");
            println!("Run: flarium-store update");
        }
        "unreadable" => {
            println!("A cached package index is present but could not be read, so its freshness is unknown.");
            println!("Run: flarium-store update");
        }
        _ => {
            match age {
                Some(a) => println!("Package index last checked {}.", age_label(a)),
                None => println!("Package index timestamp is in the future, so its age is unknown."),
            }
            if let Some(n) = count {
                println!("{n} package{} in the cached index.", if n == 1 { "" } else { "s" });
            }
            if freshness == "stale" {
                println!("That is over a week old -- run: flarium-store update");
            }
        }
    }
    println!("This card only reads the local cache; it does not contact the network and cannot say whether packages are up to date.");
    exit
}

// "Space diet": biggest installed packages first, ranked only by the
// installed (unpacked) size AirCake recorded in db.json. Download size is
// never substituted -- a package with no recorded installed size is named
// as unrecorded, not ranked on a guess. Read-only; removes nothing. The
// CLI and the window page both build their rows from this report, so the
// numbers and order cannot drift apart.
struct SpaceRow {
    name: String,
    version: String,
    bytes: i64,
}

struct SpaceReport {
    total: i64,
    ranked: Vec<SpaceRow>,
    unrecorded: Vec<String>,
}

fn build_space_report() -> Result<SpaceReport, String> {
    let db = aircake_dir().join("db.json");
    if !db.is_file() {
        return Err(format!("no installed-package record at {}", db.display()));
    }
    let installed = load_installed();
    let mut ranked: Vec<SpaceRow> = Vec::new();
    let mut unrecorded: Vec<String> = Vec::new();
    for (name, version, _offline, _dl, un) in &installed {
        match un {
            Some(bytes) => ranked.push(SpaceRow { name: name.clone(), version: version.clone(), bytes: *bytes }),
            None => unrecorded.push(name.clone()),
        }
    }
    ranked.sort_by(|a, b| b.bytes.cmp(&a.bytes).then_with(|| a.name.cmp(&b.name)));
    unrecorded.sort();
    let total: i64 = ranked.iter().map(|r| r.bytes).sum();
    Ok(SpaceReport { total, ranked, unrecorded })
}

fn space_parts_json(report: &SpaceReport, top: usize) -> (String, String) {
    let shown = &report.ranked[..report.ranked.len().min(top)];
    let rows = shown.iter().map(|row| format!(
        "{{\"name\":{},\"version\":{},\"installedBytes\":{},\"sharePercent\":{}}}",
        json_escape(&row.name), json_escape(&row.version), row.bytes,
        if report.total > 0 { format!("{:.1}", row.bytes as f64 * 100.0 / report.total as f64) } else { "null".into() }
    )).collect::<Vec<_>>().join(",");
    let unrec = report.unrecorded.iter().map(|n| json_escape(n)).collect::<Vec<_>>().join(",");
    (rows, unrec)
}

fn space_json(report: &SpaceReport, top: usize) -> String {
    let (rows, unrec) = space_parts_json(report, top);
    format!("{{\"totalRecordedBytes\":{},\"ranked\":[{}],\"unrecorded\":[{}]}}", report.total, rows, unrec)
}

// Free space for the Space page is read the same way the plan view reads
// it: from AirCake's dry-run plan free_space field. It never invents a
// number when AirCake cannot answer.
fn space_free_space_json(report: &SpaceReport) -> (String, Option<String>) {
    let package = report.ranked.first().map(|row| row.name.clone())
        .or_else(|| report.unrecorded.first().cloned());
    let Some(package) = package else { return ("null".into(), None); };
    match details::plan_raw_for(&package) {
        Ok(raw) => match Parser::parse(raw.trim()) {
            Some(plan) => match plan.get("free_space") {
                Some(fs @ Json::Obj(_)) => (json_text(fs), None),
                _ => ("null".into(), Some("AirCake's plan has no free_space record".into())),
            },
            None => ("null".into(), Some("AirCake's plan did not return JSON".into())),
        },
        Err(e) => ("null".into(), Some(e)),
    }
}

// Window bridge view for the Space page. Same report/order/sizes as
// `flarium-store space --json --top n`, plus the free space and an error
// slot instead of a made-up value.
fn space_view_json(top: usize) -> String {
    match build_space_report() {
        Ok(report) => {
            let (rows, unrec) = space_parts_json(&report, top);
            let (free_space, free_error) = space_free_space_json(&report);
            let free_error_json = free_error.as_ref().map(|e| json_escape(e)).unwrap_or_else(|| "null".into());
            format!("{{\"ok\":true,\"error\":null,\"totalRecordedBytes\":{},\"ranked\":[{}],\"unrecorded\":[{}],\"rankedCount\":{},\"freeSpace\":{},\"freeSpaceError\":{}}}",
                report.total, rows, unrec, report.ranked.len(), free_space, free_error_json)
        }
        Err(e) => format!("{{\"ok\":false,\"error\":{},\"totalRecordedBytes\":null,\"ranked\":[],\"unrecorded\":[],\"rankedCount\":0,\"freeSpace\":null,\"freeSpaceError\":null}}",
            json_escape(&e)),
    }
}

fn space_cli(args: &[String]) -> i32 {
    let mut as_json = false;
    let mut top: usize = 10;
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--json" => as_json = true,
            "--top" => {
                let Some(raw) = args.get(i + 1) else {
                    eprintln!("flarium-store: space --top needs a number"); return 2;
                };
                match raw.parse::<usize>() {
                    Ok(n) if n >= 1 => top = n,
                    _ => { eprintln!("flarium-store: space --top needs a whole number of 1 or more"); return 2; }
                }
                i += 1;
            }
            other => { eprintln!("flarium-store: unknown space option: {other}"); return 2; }
        }
        i += 1;
    }
    let report = match build_space_report() {
        Ok(report) => report,
        Err(e) => { eprintln!("flarium-store: {e}"); return 1; }
    };
    if as_json {
        println!("{}", space_json(&report, top));
        return 0;
    }
    if report.ranked.is_empty() && report.unrecorded.is_empty() {
        println!("No installed packages recorded yet.");
        return 0;
    }
    let shown = &report.ranked[..report.ranked.len().min(top)];
    println!("Biggest installed packages (recorded installed size, {} total recorded):", human_size(report.total));
    for row in shown {
        let share = if report.total > 0 { format!("{:.1}%", row.bytes as f64 * 100.0 / report.total as f64) } else { "-".into() };
        println!("{}\t{}\t{}\t{}", row.name, row.version, human_size(row.bytes), share);
    }
    if report.ranked.len() > shown.len() {
        println!("... and {} more with a recorded size (use --top to see more)", report.ranked.len() - shown.len());
    }
    if !report.unrecorded.is_empty() {
        println!("No recorded installed size (not ranked): {}", report.unrecorded.join(", "));
    }
    0
}

// Wishlist: save-for-later package names, local-only in the user state dir,
// never uploaded and never installed by itself. Listing joins the saved
// names against the cached index / installed db so a wish that has since
// been installed, or is not in the cached index yet, says so plainly.
// An unreadable wishlist file is an error and is never overwritten.
fn wishlist_path() -> PathBuf { store_state_dir().join("wishlist.json") }

fn load_wishlist() -> Result<Vec<String>, String> {
    let path = wishlist_path();
    let text = match fs::read_to_string(&path) {
        Ok(t) => t,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(Vec::new()),
        Err(e) => return Err(format!("cannot read {}: {e}", path.display())),
    };
    let bad = || format!("saved wishlist at {} could not be read; leaving it untouched", path.display());
    let Some(json) = Parser::parse(&text) else { return Err(bad()) };
    let Some(Json::Arr(items)) = json.get("packages") else { return Err(bad()) };
    let mut out: Vec<String> = Vec::new();
    for item in items {
        let Some(name) = item.as_str() else { return Err(bad()) };
        if !valid_package(name) { return Err(bad()) }
        if !out.iter().any(|n| n == name) { out.push(name.to_string()); }
    }
    out.sort();
    Ok(out)
}

fn save_wishlist(names: &[String]) -> Result<(), String> {
    let dir = store_state_dir();
    fs::create_dir_all(&dir).map_err(|e| format!("cannot create {}: {e}", dir.display()))?;
    let entries = names.iter().map(|n| json_escape(n)).collect::<Vec<_>>().join(",");
    let tmp = dir.join("wishlist.json.tmp");
    fs::write(&tmp, format!("{{\"packages\":[{entries}]}}\n"))
        .map_err(|e| format!("cannot write {}: {e}", tmp.display()))?;
    fs::rename(&tmp, wishlist_path())
        .map_err(|e| format!("cannot save {}: {e}", wishlist_path().display()))
}

// Wishlist rows for the window: same wishlist.json the CLI reads, joined
// against the cached index and installed db so the state words match.
fn wishlist_rows_json(names: &[String]) -> String {
    let index = load_index().unwrap_or_default();
    let installed: HashSet<String> = load_installed().into_iter()
        .map(|(n, ..)| n).collect();
    let rows = names.iter().map(|name| {
        let version = index.iter().find(|(n, ..)| n == name)
            .map(|(_, v, ..)| json_escape(v))
            .unwrap_or_else(|| "null".into());
        format!("{{\"name\":{},\"version\":{},\"installed\":{},\"inIndex\":{}}}",
            json_escape(name), version,
            installed.contains(name),
            index.iter().any(|(n, ..)| n == name))
    }).collect::<Vec<_>>().join(",");
    format!("[{rows}]")
}

// Window bridge view of the wishlist. An unreadable file is reported as an
// error and is never overwritten by an add or remove.
fn wishlist_view_json() -> String {
    match load_wishlist() {
        Ok(names) => format!("{{\"ok\":true,\"packages\":{},\"error\":null}}",
            wishlist_rows_json(&names)),
        Err(e) => format!("{{\"ok\":false,\"packages\":[],\"error\":{}}}",
            json_escape(&e)),
    }
}

// One wishlist change from the window. Only reads/writes wishlist.json;
// it never calls AirCake, never touches the network and never installs.
fn handle_wishlist(raw: &str) -> String {
    let action = json_field(raw, "action").unwrap_or_default();
    let package = json_field(raw, "package").unwrap_or_default();
    let mut names = match load_wishlist() {
        Ok(n) => n,
        Err(e) => {
            return format!("{{\"ok\":false,\"packages\":[],\"error\":{}}}", json_escape(&e));
        }
    };
    if !valid_package(&package) {
        let msg = format!("invalid package name: {package}");
        return format!("{{\"ok\":false,\"packages\":{},\"error\":{}}}",
            wishlist_rows_json(&names), json_escape(&msg));
    }
    let message = match action.as_str() {
        "add" => {
            if names.iter().any(|n| n == &package) {
                format!("{package} is already on your wishlist.")
            } else {
                names.push(package.clone());
                names.sort();
                match save_wishlist(&names) {
                    Ok(()) => format!("Saved {package} for later."),
                    Err(e) => {
                        return format!("{{\"ok\":false,\"packages\":{},\"error\":{}}}",
                            wishlist_rows_json(&names), json_escape(&e));
                    }
                }
            }
        }
        "remove" => {
            if !names.iter().any(|n| n == &package) {
                format!("{package} is not on your wishlist.")
            } else {
                names.retain(|n| n != &package);
                match save_wishlist(&names) {
                    Ok(()) => format!("Removed {package} from your wishlist."),
                    Err(e) => {
                        return format!("{{\"ok\":false,\"packages\":{},\"error\":{}}}",
                            wishlist_rows_json(&names), json_escape(&e));
                    }
                }
            }
        }
        other => {
            let msg = format!("unknown wishlist action: {other}");
            return format!("{{\"ok\":false,\"packages\":{},\"error\":{}}}",
                wishlist_rows_json(&names), json_escape(&msg));
        }
    };
    format!("{{\"ok\":true,\"packages\":{},\"error\":null,\"message\":{}}}",
        wishlist_rows_json(&names), json_escape(&message))
}

fn wishlist_cli(args: &[String]) -> i32 {
    let as_json = args.iter().any(|a| a == "--json");
    let positional: Vec<&str> = args.iter().map(|s| s.as_str())
        .filter(|a| *a != "--json").collect();
    let action = positional.first().copied().unwrap_or("list");
    let mut names = match load_wishlist() {
        Ok(n) => n,
        Err(e) => { eprintln!("flarium-store: {e}"); return 1; }
    };
    match action {
        "add" | "remove" => {
            let Some(pkg) = positional.get(1).copied() else {
                eprintln!("flarium-store: wishlist {action} needs a package"); return 2;
            };
            if positional.len() > 2 {
                eprintln!("flarium-store: wishlist {action} takes one package"); return 2;
            }
            if !valid_package(pkg) {
                eprintln!("flarium-store: invalid package name: {pkg}"); return 2;
            }
            if action == "add" {
                if names.iter().any(|n| n == pkg) {
                    println!("{pkg} is already on your wishlist.");
                    return 0;
                }
                names.push(pkg.to_string());
                names.sort();
            } else {
                if !names.iter().any(|n| n == pkg) {
                    eprintln!("flarium-store: {pkg} is not on your wishlist");
                    return 1;
                }
                names.retain(|n| n != pkg);
            }
            match save_wishlist(&names) {
                Ok(()) => {
                    if action == "add" {
                        let known = load_index().map(|ix| ix.iter().any(|(n, ..)| n == pkg))
                            .unwrap_or(false);
                        if known {
                            println!("Added {pkg} to your wishlist.");
                        } else {
                            println!("Added {pkg} to your wishlist (not in the cached index yet).");
                        }
                    } else {
                        println!("Removed {pkg} from your wishlist.");
                    }
                    0
                }
                Err(e) => { eprintln!("flarium-store: {e}"); 1 }
            }
        }
        "list" => {
            if positional.len() > 1 {
                eprintln!("flarium-store: wishlist list takes no package"); return 2;
            }
            let index = load_index().unwrap_or_default();
            let installed: HashSet<String> = load_installed().into_iter()
                .map(|(n, ..)| n).collect();
            if as_json {
                let rows = names.iter().map(|name| {
                    let version = index.iter().find(|(n, ..)| n == name)
                        .map(|(_, v, ..)| json_escape(v))
                        .unwrap_or_else(|| "null".into());
                    format!("{{\"name\":{},\"version\":{},\"installed\":{},\"inIndex\":{}}}",
                        json_escape(name), version,
                        installed.contains(name),
                        index.iter().any(|(n, ..)| n == name))
                }).collect::<Vec<_>>().join(",");
                println!("{{\"wishlist\":[{rows}]}}");
            } else if names.is_empty() {
                println!("Your wishlist is empty. Add one with: flarium-store wishlist add <package>");
            } else {
                for name in &names {
                    let version = index.iter().find(|(n, ..)| n == name)
                        .map(|(_, v, ..)| v.clone())
                        .unwrap_or_else(|| "-".into());
                    let state = if installed.contains(name) { "installed" }
                        else if version == "-" { "not in cached index" }
                        else { "not installed" };
                    println!("{name}\t{version}\t{state}");
                }
            }
            0
        }
        other => {
            eprintln!("flarium-store: unknown wishlist action: {other} (add, remove, list)");
            2
        }
    }
}

fn valid_package(name: &str) -> bool {
    if name.is_empty() || name.len() > 128 { return false; }
    let mut chars = name.chars();
    match chars.next() {
        Some(c) if c.is_ascii_lowercase() || c.is_ascii_digit() => {}
        _ => return false,
    }
    chars.all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || matches!(c, '.' | '_' | '+' | '-'))
}

fn usage() {
    println!("flarium-store {VERSION} -- Flair Store (AirCake frontend)\n\
usage: flarium-store [--window]\n\
       flarium-store list\n\
       flarium-store search <text>\n\
       flarium-store installed\n\
       flarium-store info <package> [--json]\n\
       flarium-store plan <package> [--json]\n\
       flarium-store install <package>\n\
       flarium-store remove <package>\n\
       flarium-store update\n\
       flarium-store history [--json]\n\
       flarium-store new [--json] [--peek]\n\
       flarium-store space [--json] [--top <n>]\n\
       flarium-store freshness [--json]\n\
       flarium-store wishlist [list] [--json]\n\
       flarium-store wishlist <add|remove> <package>\n\
       flarium-store --privileged <update|install|remove> [package]\n\
       flarium-store --version");
}

fn qml_path() -> Option<PathBuf> {
    if let Ok(p) = env::var("FLARIUM_STORE_QML") {
        let p = PathBuf::from(p);
        if p.is_file() { return Some(p); }
    }
    for p in ["/usr/local/share/flarium/flarium-store.qml", "/usr/share/flarium/flarium-store.qml"] {
        let p = PathBuf::from(p);
        if p.is_file() { return Some(p); }
    }
    let local = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("qml/main.qml");
    if local.is_file() { Some(local) } else { None }
}

fn packages_json() -> String {
    let mut s = String::from("[");
    for (i, p) in packages().iter().enumerate() {
        if i > 0 { s.push(','); }
        s.push_str(&format!("{{\"name\":{},\"version\":{},\"description\":{},\"installed\":{},\"offline\":{},\"downloadSize\":{},\"installedSize\":{}}}",
            json_escape(&p.name), json_escape(&p.version), json_escape(&p.description),
            if p.installed { "true" } else { "false" },
            match p.offline { Some(true) => "true", Some(false) => "false", None => "null" },
            p.download_bytes.map(|n| n.to_string()).unwrap_or_else(|| "null".into()),
            p.unpacked_bytes.map(|n| n.to_string()).unwrap_or_else(|| "null".into())));
    }
    s.push(']');
    s
}

fn percent_decode(text: &str) -> String {
    let bytes = text.as_bytes();
    let mut out = Vec::new();
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' && i + 2 < bytes.len() {
            if let Ok(hex) = std::str::from_utf8(&bytes[i + 1..i + 3]) {
                if let Ok(v) = u8::from_str_radix(hex, 16) {
                    out.push(v); i += 3; continue;
                }
            }
        }
        if bytes[i] == b'+' { out.push(b' '); } else { out.push(bytes[i]); }
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

fn query_param(query: &str, key: &str) -> Option<String> {
    query.split('&').find_map(|pair| {
        let (k, v) = pair.split_once('=')?;
        if k == key { Some(percent_decode(v)) } else { None }
    })
}

fn state_json(port: u16, token: &str) -> String {
    let has_index = aircake_dir().join("index-cache.json").is_file();
    let autotest = env::var("FLARIUM_STORE_AUTOTEST").map(|v| v == "1").unwrap_or(false);
    let autotest_delay = env::var("FLARIUM_STORE_AUTOTEST_DELAY_MS")
        .ok()
        .and_then(|v| v.parse::<u64>().ok())
        .unwrap_or(1200);
    let start_page = match env::var("FLARIUM_STORE_PAGE").unwrap_or_default().as_str() {
        "history" => "history",
        "wishlist" => "wishlist",
        "space" => "space",
        _ => "packages",
    };
    format!("{{\"indexAvailable\":{},\"bridgePort\":{},\"bridgeToken\":{},\"autotest\":{},\"autotestDelay\":{},\"startPage\":{},\"freshness\":{},\"history\":{},\"packages\":{}}}",
        if has_index { "true" } else { "false" }, port, json_escape(token),
        if autotest { "true" } else { "false" }, autotest_delay, json_escape(start_page),
        freshness_view_json(), history_json(), packages_json())
}

// Run the privileged part of an action. This branch is reached only through
// doas (or when flarium-store already runs as root), and it refuses to run
// without root so a direct call cannot bypass the password check.
fn privileged_aircake(action: &str, package: Option<&str>) -> (bool, String) {
    if !is_root() {
        return (false, format!("{APP}: --privileged needs root; run it through doas"));
    }
    let args: Vec<String> = match action {
        "update" => vec!["update".into()],
        "install" | "remove" => {
            let Some(pkg) = package else {
                return (false, format!("{APP}: {action} needs a package name"));
            };
            if !valid_package(pkg) {
                return (false, format!("{APP}: invalid package name: {pkg}"));
            }
            vec!["-y".into(), action.into(), pkg.into()]
        }
        other => return (false, format!("{APP}: unknown action: {other}")),
    };
    let bin = aircake_bin();
    match Command::new(&bin).args(&args).output() {
        Ok(out) => {
            let mut text = String::from_utf8_lossy(&out.stdout).into_owned();
            let err = String::from_utf8_lossy(&out.stderr);
            if !err.is_empty() {
                if !text.is_empty() && !text.ends_with('\n') { text.push('\n'); }
                text.push_str(&err);
            }
            let ok = out.status.success();
            if ok {
                println!("{}", text.trim_end());
            } else {
                let msg = if text.trim().is_empty() {
                    format!("aircake {action} failed with exit {}", out.status.code().unwrap_or(1))
                } else {
                    text.trim().to_string()
                };
                eprintln!("{msg}");
            }
            (ok, text.trim().to_string())
        }
        Err(e) => {
            let msg = format!("{APP}: cannot run {bin}: {e}");
            eprintln!("{msg}");
            (false, msg)
        }
    }
}

// Open a pty pair for doas, so doas can ask for the password on /dev/tty even
// when the Store was started from the desktop menu with no terminal.
fn open_pty() -> Result<(File, File), String> {
    let master = OpenOptions::new().read(true).write(true).open("/dev/ptmx")
        .map_err(|e| format!("cannot open /dev/ptmx: {e}"))?;
    let fd = master.as_raw_fd();
    let mut unlock: i32 = 0;
    if unsafe { ioctl(fd, TIOCSPTLCK, &mut unlock as *mut i32) } != 0 {
        return Err(format!("cannot unlock pty: {}", std::io::Error::last_os_error()));
    }
    let mut number: u32 = 0;
    if unsafe { ioctl(fd, TIOCGPTN, &mut number as *mut u32) } != 0 {
        return Err(format!("cannot read pty number: {}", std::io::Error::last_os_error()));
    }
    let slave = OpenOptions::new().read(true).write(true)
        .open(format!("/dev/pts/{number}"))
        .map_err(|e| format!("cannot open /dev/pts/{number}: {e}"))?;
    Ok((master, slave))
}

// Run the Store itself as root through doas. The password comes from the
// window, is written to the pty only when doas asks for it, and is never put
// on a command line or in the environment.
fn run_elevated(action: &str, package: Option<&str>, password: &str) -> (bool, String) {
    if is_root() {
        return privileged_aircake(action, package);
    }
    let exe = match env::current_exe() {
        Ok(p) => p,
        Err(e) => return (false, format!("{APP}: cannot find own executable: {e}")),
    };
    let doas = env::var("FLARIUM_DOAS_BIN").unwrap_or_else(|_| "doas".into());
    let (master, slave) = match open_pty() {
        Ok(pair) => pair,
        Err(e) => return (false, format!("{APP}: {e}")),
    };
    let slave_fd = slave.as_raw_fd();
    let slave_err = match slave.try_clone() {
        Ok(f) => f,
        Err(e) => return (false, format!("{APP}: cannot use pty: {e}")),
    };
    let mut master_writer = match master.try_clone() {
        Ok(f) => f,
        Err(e) => return (false, format!("{APP}: cannot use pty: {e}")),
    };

    let mut cmd = Command::new(&doas);
    cmd.arg("--").arg(&exe).arg("--privileged").arg(action);
    if let Some(pkg) = package { cmd.arg(pkg); }
    cmd.stdin(Stdio::from(slave));
    cmd.stdout(Stdio::piped());
    // doas writes its password prompt to stderr and reads the answer from
    // /dev/tty; put stderr on the pty too so the prompt reaches our reader.
    cmd.stderr(Stdio::from(slave_err));
    cmd.env_remove("FLARIUM_STORE_PASSWORD");
    unsafe {
        cmd.pre_exec(move || {
            if setsid() < 0 { return Err(std::io::Error::last_os_error()); }
            // The pty slave becomes the controlling terminal, so doas can open
            // /dev/tty and read the password from it.
            if ioctl(slave_fd, TIOCSCTTY, 0) < 0 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(())
        });
    }
    let mut child = match cmd.spawn() {
        Ok(c) => c,
        Err(e) => return (false, format!("{APP}: cannot run {doas}: {e}")),
    };

    // Drop the Command now: it still owns the parent's copies of the pty
    // slave fds. If they stay open, the master never sees EOF when doas exits
    // and the pty reader thread blocks forever.
    drop(cmd);
    // Read the pty and answer doas's password prompt.
    let password = password.replace(['\r', '\n'], "");
    let pw_for_pty = password.clone();
    let pty_thread = thread::spawn(move || {
        let mut reader = BufReader::new(master);
        let mut seen = String::new();
        let mut captured = String::new();
        let mut attempts = 0u8;
        let mut buf = [0u8; 256];
        loop {
            match reader.read(&mut buf) {
                Ok(0) => break,
                Ok(n) => {
                    let chunk = String::from_utf8_lossy(&buf[..n]).into_owned();
                    captured.push_str(&chunk);
                    seen.push_str(&chunk);
                    // Answer every password prompt (doas retries after a wrong
                    // password, up to its own limit), then let it exit instead
                    // of waiting for input that never comes.
                    if seen.to_lowercase().contains("password") && attempts < 4 {
                        let _ = master_writer.write_all(pw_for_pty.as_bytes());
                        let _ = master_writer.write_all(b"\n");
                        let _ = master_writer.flush();
                        attempts += 1;
                        seen.clear();
                    } else if seen.len() > 512 {
                        let tail = seen.split_off(seen.len() - 64);
                        seen = tail;
                    }
                }
                Err(_) => break,
            }
        }
        captured
    });

    let out = match child.wait_with_output() {
        Ok(o) => o,
        Err(e) => {
            let _ = pty_thread.join();
            return (false, format!("{APP}: doas failed: {e}"));
        }
    };
    let pty_text = pty_thread.join().unwrap_or_default()
        .replace(&password, "[hidden]");
    // Keep doas's error lines, drop its echoed password prompt line.
    let pty_clean: String = pty_text
        .replace("\r\n", "\n")
        .replace('\r', "\n")
        .lines()
        .filter(|l| !l.to_lowercase().contains("password:"))
        .collect::<Vec<_>>()
        .join("\n");
    let mut text = String::from_utf8_lossy(&out.stdout).into_owned();
    let err = String::from_utf8_lossy(&out.stderr);
    let mut extra = String::new();
    extra.push_str(&err);
    if !pty_clean.trim().is_empty() {
        if !extra.is_empty() && !extra.ends_with('\n') { extra.push('\n'); }
        extra.push_str(pty_clean.trim());
    }
    if !extra.trim().is_empty() {
        if !text.is_empty() && !text.ends_with('\n') { text.push('\n'); }
        text.push_str(&extra);
    }
    let ok = out.status.success();
    let mut message = text.trim().to_string();
    if message.is_empty() {
        if ok {
            message = match action {
                "update" => "Index updated.".into(),
                "install" => format!("Installed {}.", package.unwrap_or("")),
                "remove" => format!("Removed {}.", package.unwrap_or("")),
                _ => "Done.".into(),
            };
        } else {
            message = format!("{doas} failed with exit {}.", out.status.code().unwrap_or(1));
        }
    }
    (ok, message)
}

// One action from the window. Returns the JSON the QML shows.
fn handle_action(raw: &str) -> String {
    let action = json_field(raw, "action").unwrap_or_default();
    let package = json_field(raw, "package").unwrap_or_default();
    let mut password = json_field(raw, "password").unwrap_or_default();
    if password.is_empty() {
        if let Ok(path) = env::var("FLARIUM_STORE_PASSWORD_FILE") {
            if let Ok(text) = fs::read_to_string(&path) {
                password = text.trim_end_matches(['\r', '\n']).to_string();
            }
        }
    }
    let pkg = if package.is_empty() { None } else { Some(package.as_str()) };
    let result = match action.as_str() {
        "install" | "remove" => {
            match pkg {
                Some(p) if valid_package(p) => run_elevated(&action, pkg, &password),
                Some(p) => (false, format!("Invalid package name: {p}")),
                None => (false, format!("{action} needs a package name")),
            }
        }
        "update" => run_elevated("update", None, &password),
        "refresh" => (true, "Refreshed.".into()),
        other => (false, format!("Unknown action: {other}")),
    };
    let has_index = aircake_dir().join("index-cache.json").is_file();
    let mut message = result.1;
    if message.len() > 8000 { message.truncate(8000); }
    format!("{{\"ok\":{},\"message\":{},\"indexAvailable\":{},\"freshness\":{},\"history\":{},\"packages\":{}}}",
        if result.0 { "true" } else { "false" },
        json_escape(&message),
        if has_index { "true" } else { "false" },
        freshness_view_json(),
        history_json(),
        packages_json())
}

fn token_matches(a: &str, b: &str) -> bool {
    if a.len() != b.len() { return false; }
    let mut diff = 0u8;
    for (x, y) in a.bytes().zip(b.bytes()) { diff |= x ^ y; }
    diff == 0
}

fn write_http(stream: &mut TcpStream, status: &str, body: &str) {
    let header = format!(
        "HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nAccess-Control-Allow-Origin: *\r\nAccess-Control-Allow-Headers: Content-Type\r\nAccess-Control-Allow-Methods: POST, GET, OPTIONS\r\nConnection: close\r\n\r\n",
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
                if buf.len() > 1024 * 1024 { break; }
            }
            Err(_) => break,
        }
    }
    let Some(end) = header_end else {
        write_http(&mut stream, "400 Bad Request", "{\"ok\":false,\"message\":\"bad request\"}");
        return;
    };
    let head = String::from_utf8_lossy(&buf[..end]).into_owned();
    let first = head.lines().next().unwrap_or("");
    let mut parts = first.split_whitespace();
    let method = parts.next().unwrap_or("");
    let path = parts.next().unwrap_or("");
    if method == "OPTIONS" {
        write_http(&mut stream, "204 No Content", "");
        return;
    }
    if method == "GET" && path == "/data" {
        let has_index = aircake_dir().join("index-cache.json").is_file();
        let body = format!("{{\"indexAvailable\":{},\"freshness\":{},\"history\":{},\"packages\":{}}}",
            if has_index { "true" } else { "false" }, freshness_view_json(),
            history_json(), packages_json());
        write_http(&mut stream, "200 OK", &body);
        return;
    }
    if method == "GET" && path == "/history" {
        write_http(&mut stream, "200 OK", &history_json());
        return;
    }
    if method == "GET" && (path == "/space" || path.starts_with("/space?")) {
        let query = path.split_once('?').map(|(_, q)| q).unwrap_or("");
        let top = match query_param(query, "top") {
            None => 10,
            Some(raw) => match raw.parse::<usize>() {
                Ok(n) if n >= 1 => n,
                _ => {
                    write_http(&mut stream, "400 Bad Request", "{\"ok\":false,\"error\":\"space top must be a whole number of 1 or more\",\"ranked\":[],\"unrecorded\":[]}");
                    return;
                }
            },
        };
        write_http(&mut stream, "200 OK", &space_view_json(top));
        return;
    }
    if method == "GET" && path == "/freshness" {
        write_http(&mut stream, "200 OK", &freshness_view_json());
        return;
    }
    if method == "GET" && path == "/wishlist" {
        write_http(&mut stream, "200 OK", &wishlist_view_json());
        return;
    }
    if method == "POST" && path == "/wishlist" {
        let body = String::from_utf8_lossy(&buf[end..]).into_owned();
        let got = json_field(&body, "token").unwrap_or_default();
        if !token_matches(&got, token) {
            write_http(&mut stream, "403 Forbidden", "{\"ok\":false,\"packages\":[],\"error\":\"bad token\"}");
            return;
        }
        let response = handle_wishlist(&body);
        write_http(&mut stream, "200 OK", &response);
        return;
    }
    if method == "GET" && (path == "/info" || path.starts_with("/info?")) {
        let query = path.split_once('?').map(|(_, q)| q).unwrap_or("");
        let pkg = query_param(query, "package").unwrap_or_default();
        if !valid_package(&pkg) {
            write_http(&mut stream, "400 Bad Request", &format!("{{\"error\":{}}}", json_escape(&format!("invalid package name: {pkg}"))));
            return;
        }
        match details::gather_info(&pkg) {
            Ok(body) => write_http(&mut stream, "200 OK", &body),
            Err(e) => write_http(&mut stream, "404 Not Found", &format!("{{\"error\":{}}}", json_escape(&e))),
        }
        return;
    }
    if method == "GET" && (path == "/plan" || path.starts_with("/plan?")) {
        let query = path.split_once('?').map(|(_, q)| q).unwrap_or("");
        let pkg = query_param(query, "package").unwrap_or_default();
        if !valid_package(&pkg) {
            write_http(&mut stream, "400 Bad Request", &format!("{{\"error\":{}}}", json_escape(&format!("invalid package name: {pkg}"))));
            return;
        }
        match details::plan_raw_for(&pkg) {
            Ok(raw) => write_http(&mut stream, "200 OK", raw.trim()),
            Err(e) => write_http(&mut stream, "500 Internal Server Error", &format!("{{\"error\":{}}}", json_escape(&e))),
        }
        return;
    }
    if method == "GET" && path.starts_with("/autotest?") {
        // Test automation only: return the action the boot proof asked the
        // real window to run. The password is read from a user-owned file and
        // never written into the generated QML.
        let query = &path["/autotest?".len()..];
        let got = query.split('&').find_map(|pair| {
            let (k, v) = pair.split_once('=')?;
            if k == "token" { Some(v.to_string()) } else { None }
        }).unwrap_or_default();
        if !token_matches(&got, token) {
            write_http(&mut stream, "403 Forbidden", "{\"ok\":false,\"message\":\"bad token\"}");
            return;
        }
        if env::var("FLARIUM_STORE_AUTOTEST").map(|v| v == "1").unwrap_or(false) {
            let action = env::var("FLARIUM_STORE_AUTOTEST_ACTION").unwrap_or_else(|_| "update".into());
            let package = env::var("FLARIUM_STORE_AUTOTEST_PACKAGE").unwrap_or_default();
            let mut password = String::new();
            if let Ok(p) = env::var("FLARIUM_STORE_AUTOTEST_PASSWORD_FILE") {
                if let Ok(t) = fs::read_to_string(p) {
                    password = t.trim_end_matches(['\r', '\n']).to_string();
                }
            }
            let body = format!("{{\"action\":{},\"package\":{},\"password\":{}}}",
                json_escape(&action), json_escape(&package), json_escape(&password));
            write_http(&mut stream, "200 OK", &body);
        } else {
            write_http(&mut stream, "404 Not Found", "{\"ok\":false,\"message\":\"no autotest\"}");
        }
        return;
    }
    if method == "POST" && path == "/action" {
        let body = String::from_utf8_lossy(&buf[end..]).into_owned();
        let got = json_field(&body, "token").unwrap_or_default();
        if !token_matches(&got, token) {
            write_http(&mut stream, "403 Forbidden", "{\"ok\":false,\"message\":\"bad token\",\"indexAvailable\":false,\"packages\":[]}");
            return;
        }
        let response = handle_action(&body);
        println!("flarium-store: action result {}", response);
        let _ = std::io::stdout().flush();
        write_http(&mut stream, "200 OK", &response);
        return;
    }
    write_http(&mut stream, "404 Not Found", "{\"ok\":false,\"message\":\"not found\"}");
}

fn make_token() -> String {
    let mut bytes = [0u8; 16];
    if let Ok(mut f) = File::open("/dev/urandom") {
        let _ = f.read_exact(&mut bytes);
    } else {
        let seed = format!("{}-{}", std::process::id(), VERSION);
        for (i, b) in seed.bytes().enumerate() { bytes[i % 16] ^= b; }
    }
    let mut out = String::new();
    for b in bytes { out.push_str(&format!("{b:02x}")); }
    out
}

fn open_window() -> i32 {
    let Some(src) = qml_path() else { eprintln!("flarium-store: QML window file not found"); return 1; };
    let template = match fs::read_to_string(&src) {
        Ok(t) => t, Err(e) => { eprintln!("flarium-store: cannot read {}: {e}", src.display()); return 1; }
    };
    if !template.contains("@FLARIUM_DATA@") {
        eprintln!("flarium-store: {} has no @FLARIUM_DATA@", src.display()); return 1;
    }
    let listener = match TcpListener::bind("127.0.0.1:0") {
        Ok(l) => l,
        Err(e) => { eprintln!("flarium-store: cannot bind local bridge: {e}"); return 1; }
    };
    let port = match listener.local_addr() {
        Ok(a) => a.port(),
        Err(e) => { eprintln!("flarium-store: cannot read bridge address: {e}"); return 1; }
    };
    let token = make_token();
    let qml = template.replace("@FLARIUM_DATA@", &state_json(port, &token));
    let home = env::var("HOME").unwrap_or_else(|_| "/tmp".into());
    let xdg = env::var("XDG_DATA_HOME").unwrap_or_else(|_| format!("{home}/.local/share"));
    let pkg = PathBuf::from(xdg).join("plasma/plasmoids").join(PLUGIN);
    if let Err(e) = fs::create_dir_all(pkg.join("contents/ui")) {
        eprintln!("flarium-store: cannot create {}: {e}", pkg.display()); return 1;
    }
    if let Err(e) = fs::write(pkg.join("contents/ui/main.qml"), qml) {
        eprintln!("flarium-store: cannot write QML: {e}"); return 1;
    }
    let meta = format!(
        "{{\n  \"KPlugin\": {{\n    \"Id\": \"{PLUGIN}\",\n    \"Name\": \"Flair Store\",\n    \"Description\": \"FlairiumOS AirCake package store\",\n    \"Icon\": \"flarium-store\",\n    \"Authors\": [{{ \"Name\": \"OpenFiddles\" }}],\n    \"Category\": \"System\",\n    \"Version\": \"{VERSION}\",\n    \"License\": \"MIT\"\n  }},\n  \"KPackageStructure\": \"Plasma/Applet\",\n  \"X-Plasma-API-Minimum-Version\": \"6.0\"\n}}\n");
    if let Err(e) = fs::write(pkg.join("metadata.json"), meta) {
        eprintln!("flarium-store: cannot write metadata: {e}"); return 1;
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

    // Test hook: run only the real local bridge so tests can read the same
    // JSON the window page reads, then wait to be stopped.
    if env::var("FLARIUM_STORE_BRIDGE_STDOUT").map(|v| v == "1").unwrap_or(false) {
        println!("{{\"bridgePort\":{port},\"bridgeToken\":{}}}", json_escape(&token));
        let _ = std::io::stdout().flush();
        loop { thread::sleep(Duration::from_secs(60)); }
    }

    let mut child = match Command::new("plasmawindowed").arg(PLUGIN)
        .stdout(Stdio::piped()).stderr(Stdio::piped()).spawn() {
        Ok(c) => c,
        Err(e) => {
            eprintln!("flarium-store: cannot start plasmawindowed: {e}");
            stop.store(true, Ordering::Relaxed);
            let _ = server.join();
            return 1;
        }
    };
    let mut readers = Vec::new();
    if let Some(out) = child.stdout.take() {
        readers.push(thread::spawn(move || {
            for line in BufReader::new(out).lines().map_while(Result::ok) {
                println!("{line}");
                let _ = std::io::stdout().flush();
            }
        }));
    }
    if let Some(err) = child.stderr.take() {
        readers.push(thread::spawn(move || {
            for line in BufReader::new(err).lines().map_while(Result::ok) {
                eprintln!("{line}");
                let _ = std::io::stderr().flush();
            }
        }));
    }
    let status = child.wait();
    stop.store(true, Ordering::Relaxed);
    let _ = server.join();
    for r in readers { let _ = r.join(); }
    match status {
        Ok(s) => s.code().unwrap_or(1),
        Err(e) => { eprintln!("flarium-store: plasmawindowed failed: {e}"); 1 }
    }
}

// CLI actions elevate with doas. A password file (for boot proofs and
// scripted checks) goes through the pty helper; otherwise doas asks on the
// current terminal itself.
fn cli_elevated(action: &str, package: Option<&str>) -> i32 {
    if is_root() {
        let (ok, msg) = privileged_aircake(action, package);
        return if ok { 0 } else { println!("{msg}"); 1 };
    }
    if let Ok(path) = env::var("FLARIUM_STORE_PASSWORD_FILE") {
        let password = match fs::read_to_string(&path) {
            Ok(t) => t.trim_end_matches(['\r', '\n']).to_string(),
            Err(e) => { eprintln!("{APP}: cannot read password file {path}: {e}"); return 1; }
        };
        let (ok, msg) = run_elevated(action, package, &password);
        if !msg.is_empty() { println!("{msg}"); }
        return if ok { 0 } else { 1 };
    }
    let exe = match env::current_exe() {
        Ok(p) => p,
        Err(e) => { eprintln!("{APP}: cannot find own executable: {e}"); return 1; }
    };
    let doas = env::var("FLARIUM_DOAS_BIN").unwrap_or_else(|_| "doas".into());
    let mut cmd = Command::new(&doas);
    cmd.arg("--").arg(&exe).arg("--privileged").arg(action);
    if let Some(pkg) = package { cmd.arg(pkg); }
    match cmd.status() {
        Ok(s) => s.code().unwrap_or(1),
        Err(e) => { eprintln!("{APP}: cannot run {doas}: {e}"); 1 }
    }
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    let code = match args.first().map(|s| s.as_str()) {
        None => open_window(),
        Some("--window") | Some("window") => open_window(),
        Some("--privileged") => {
            let action = args.get(1).map(|s| s.as_str()).unwrap_or("");
            let pkg = args.get(2).map(|s| s.as_str());
            let (ok, msg) = privileged_aircake(action, pkg);
            if !ok { eprintln!("{msg}"); }
            if ok { 0 } else { 1 }
        }
        Some("--version") | Some("-V") => { println!("{APP} {VERSION}"); 0 }
        Some("--help") | Some("-h") | Some("help") => { usage(); 0 }
        Some("list") => {
            if load_index().is_none() {
                eprintln!("flarium-store: no cached index at {} (run: flarium-store update)", aircake_dir().join("index-cache.json").display());
                1
            } else {
                for p in packages() { println!("{}\t{}\t{}\t{}\t{}", p.name, p.version, if p.installed { "installed" } else { "" }, offline_label(p.offline), size_label(p.download_bytes, p.unpacked_bytes)); }
                0
            }
        }
        Some("search") => {
            let Some(q) = args.get(1) else { eprintln!("flarium-store: search needs text"); std::process::exit(2); };
            let q = q.to_lowercase();
            for p in packages() {
                if p.name.to_lowercase().contains(&q) || p.description.to_lowercase().contains(&q) {
                    println!("{}\t{}\t{}\t{}\t{}", p.name, p.version, p.description, offline_label(p.offline), size_label(p.download_bytes, p.unpacked_bytes));
                }
            }
            0
        }
        Some("installed") => {
            for (name, version, offline, dl, un) in load_installed() { println!("{}\t{}\t{}\t{}", name, version, offline_label(offline), size_label(dl, un)); }
            0
        }
        Some("info") | Some("show") => match args.get(1) {
            Some(pkg) if valid_package(pkg) => details::info_cli(pkg, args.iter().skip(2).any(|a| a == "--json")),
            Some(pkg) => { eprintln!("flarium-store: invalid package name: {pkg}"); 2 }
            None => { eprintln!("flarium-store: info needs a package"); 2 }
        },
        Some("plan") => match args.get(1) {
            Some(pkg) => details::plan_cli(pkg, args.iter().skip(2).any(|a| a == "--json")),
            None => { eprintln!("flarium-store: plan needs a package"); 2 }
        },
        Some("install") => match args.get(1) {
            Some(pkg) if valid_package(pkg) => cli_elevated("install", Some(pkg)),
            Some(pkg) => { eprintln!("flarium-store: invalid package name: {pkg}"); 2 }
            None => { eprintln!("flarium-store: install needs a package"); 2 }
        },
        Some("remove") => match args.get(1) {
            Some(pkg) if valid_package(pkg) => cli_elevated("remove", Some(pkg)),
            Some(pkg) => { eprintln!("flarium-store: invalid package name: {pkg}"); 2 }
            None => { eprintln!("flarium-store: remove needs a package"); 2 }
        },
        Some("update") => cli_elevated("update", None),
        Some("history") => history_cli(args.iter().skip(1).any(|a| a == "--json")),
        Some("new") => new_cli(
            args.iter().skip(1).any(|a| a == "--json"),
            args.iter().skip(1).any(|a| a == "--peek")),
        Some("space") => space_cli(&args[1..]),
        Some("freshness") => freshness_cli(&args[1..]),
        Some("wishlist") => wishlist_cli(&args[1..]),
        Some(other) => { eprintln!("flarium-store: unknown command: {other}"); usage(); 2 }
    };
    if code != 0 { std::process::exit(code); }
}

