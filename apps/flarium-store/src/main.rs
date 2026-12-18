//! flarium-store -- Flair Store, the AirCake frontend.
//! Reads AirCake's cached index and installed database; installs and removes
//! through `aircake -y install/remove`. Std-only Rust, QML via plasmawindowed.
use std::env;
use std::fs;
use std::path::PathBuf;
use std::process::Command;

const VERSION: &str = "0.2.0";
const APP: &str = "flarium-store";
const PLUGIN: &str = "org.flarium.store";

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
        let v = p.value()?;
        Some(v)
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
    fn string(&mut self) -> Option<String> {
        if *self.b.get(self.i)? != b'"' { return None; }
        self.i += 1;
        let mut out = String::new();
        while self.i < self.b.len() {
            let c = self.b[self.i]; self.i += 1;
            match c {
                b'"' => return Some(out),
                b'\\' => {
                    let e = *self.b.get(self.i)?; self.i += 1;
                    match e {
                        b'"' => out.push('"'), b'\\' => out.push('\\'), b'/' => out.push('/'),
                        b'n' => out.push('\n'), b'r' => out.push('\r'), b't' => out.push('\t'),
                        b'b' => out.push('\u{8}'), b'f' => out.push('\u{c}'),
                        b'u' => {
                            let hex = std::str::from_utf8(self.b.get(self.i..self.i + 4)?).ok()?;
                            self.i += 4;
                            let v = u32::from_str_radix(hex, 16).ok()?;
                            out.push(char::from_u32(v).unwrap_or('\u{fffd}'));
                        }
                        _ => return None,
                    }
                }
                _ => out.push(c as char),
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
struct Pkg { name: String, version: String, description: String, installed: bool }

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

fn map_packages(map: &Json) -> Vec<(String, String, String)> {
    let mut out = Vec::new();
    if let Json::Obj(items) = map {
        for (key, val) in items {
            let name = val.get("name").and_then(|v| v.as_str()).unwrap_or(key).to_string();
            let version = val.get("version").and_then(|v| v.as_str()).unwrap_or("0").to_string();
            let description = val.get("description").and_then(|v| v.as_str()).unwrap_or("").to_string();
            out.push((name, version, description));
        }
    }
    out.sort_by(|a, b| a.0.cmp(&b.0));
    out
}

fn load_installed() -> Vec<(String, String)> {
    let dir = aircake_dir();
    let Some(json) = load_json_file(&dir.join("db.json")) else { return Vec::new(); };
    let mut out = Vec::new();
    if let Some(map) = package_map(&json) {
        for (name, version, _) in map_packages(map) { out.push((name, version)); }
    }
    out
}

fn load_index() -> Option<Vec<(String, String, String)>> {
    let dir = aircake_dir();
    let json = load_json_file(&dir.join("index-cache.json"))?;
    let map = package_map(&json)?;
    Some(map_packages(map))
}

fn packages() -> Vec<Pkg> {
    let installed: std::collections::HashSet<String> = load_installed().into_iter().map(|(n, _)| n).collect();
    if let Some(index) = load_index() {
        return index.into_iter().map(|(name, version, description)| Pkg {
            installed: installed.contains(&name), name, version, description,
        }).collect();
    }
    load_installed().into_iter().map(|(name, version)| Pkg {
        installed: true, name, version, description: "installed package".into(),
    }).collect()
}

fn aircake(args: &[&str]) -> i32 {
    let bin = env::var("FLARIUM_AIRCAKE_BIN").unwrap_or_else(|_| "aircake".into());
    match Command::new(&bin).args(args).status() {
        Ok(s) => s.code().unwrap_or(1),
        Err(e) => { eprintln!("flarium-store: cannot run {bin}: {e}"); 1 }
    }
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

fn usage() {
    println!("flarium-store {VERSION} -- Flair Store (AirCake frontend)\n\
usage: flarium-store [--window]\n\
       flarium-store list\n\
       flarium-store search <text>\n\
       flarium-store installed\n\
       flarium-store install <package>\n\
       flarium-store remove <package>\n\
       flarium-store update\n\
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

fn data_json() -> String {
    let dir = aircake_dir();
    let has_index = dir.join("index-cache.json").is_file();
    let pkgs = packages();
    let mut s = format!("{{\"indexAvailable\":{},\"packages\":[", if has_index { "true" } else { "false" });
    for (i, p) in pkgs.iter().enumerate() {
        if i > 0 { s.push(','); }
        s.push_str(&format!("{{\"name\":{},\"version\":{},\"description\":{},\"installed\":{}}}",
            json_escape(&p.name), json_escape(&p.version), json_escape(&p.description),
            if p.installed { "true" } else { "false" }));
    }
    s.push_str("]}");
    s
}

fn handle_action(raw: &str) -> i32 {
    let action = json_field(raw, "action").unwrap_or_default();
    match action.as_str() {
        "install" => {
            let Some(pkg) = json_field(raw, "package") else { eprintln!("flarium-store: install needs a package"); return 2; };
            aircake(&["-y", "install", &pkg])
        }
        "remove" => {
            let Some(pkg) = json_field(raw, "package") else { eprintln!("flarium-store: remove needs a package"); return 2; };
            aircake(&["-y", "remove", &pkg])
        }
        "update" => aircake(&["update"]),
        "refresh" => 0,
        other => { eprintln!("flarium-store: unknown action: {other}"); 2 }
    }
}

fn open_window() -> i32 {
    let Some(src) = qml_path() else { eprintln!("flarium-store: QML window file not found"); return 1; };
    let template = match fs::read_to_string(&src) {
        Ok(t) => t, Err(e) => { eprintln!("flarium-store: cannot read {}: {e}", src.display()); return 1; }
    };
    if !template.contains("@FLARIUM_DATA@") {
        eprintln!("flarium-store: {} has no @FLARIUM_DATA@", src.display()); return 1;
    }
    let qml = template.replace("@FLARIUM_DATA@", &data_json());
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
    let out = match Command::new("plasmawindowed").arg(PLUGIN).output() {
        Ok(o) => o, Err(e) => { eprintln!("flarium-store: cannot start plasmawindowed: {e}"); return 1; }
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
        Some("list") => {
            if load_index().is_none() {
                eprintln!("flarium-store: no cached index at {} (run: flarium-store update)", aircake_dir().join("index-cache.json").display());
                1
            } else {
                for p in packages() { println!("{}\t{}\t{}", p.name, p.version, if p.installed { "installed" } else { "" }); }
                0
            }
        }
        Some("search") => {
            let Some(q) = args.get(1) else { eprintln!("flarium-store: search needs text"); std::process::exit(2); };
            let q = q.to_lowercase();
            for p in packages() {
                if p.name.to_lowercase().contains(&q) || p.description.to_lowercase().contains(&q) {
                    println!("{}\t{}\t{}", p.name, p.version, p.description);
                }
            }
            0
        }
        Some("installed") => {
            for (name, version) in load_installed() { println!("{}\t{}", name, version); }
            0
        }
        Some("install") => match args.get(1) {
            Some(pkg) => aircake(&["-y", "install", pkg]),
            None => { eprintln!("flarium-store: install needs a package"); 2 }
        },
        Some("remove") => match args.get(1) {
            Some(pkg) => aircake(&["-y", "remove", pkg]),
            None => { eprintln!("flarium-store: remove needs a package"); 2 }
        },
        Some("update") => aircake(&["update"]),
        Some(other) => { eprintln!("flarium-store: unknown command: {other}"); usage(); 2 }
    };
    if code != 0 { std::process::exit(code); }
}
