//! flarium-archive -- Flair Archive, list/extract/create/add archives.
//! Engines: unzip/zip, 7zip and tar with gzip/xz. The flarium-archive AirCake
//! package requires them, so the image installs them with the app.
//! Extraction is traversal-guarded before anything is unpacked. Std-only Rust.
use std::env;
use std::fs;
use std::io::{Read, Write};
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
        "zip" => match Command::new("unzip").args(["-Z1", archive]).output() {
            Ok(o) if o.status.success() => String::from_utf8_lossy(&o.stdout).into_owned(),
            Ok(o) => {
                let out = String::from_utf8_lossy(&o.stdout);
                let err = String::from_utf8_lossy(&o.stderr);
                // unzip exits 1 for a valid empty archive with no entries.
                if out.trim() == "Empty zipfile." || err.contains("zipfile is empty") {
                    String::new()
                } else {
                    return Err(format!("unzip: {}", err.trim()));
                }
            }
            Err(e) => return Err(format!("cannot run unzip: {e}")),
        },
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

struct PeekEntry { name: String, size: Option<u64>, kind: &'static str }

fn peek_entries(archive: &str) -> Result<Vec<PeekEntry>, String> {
    let k = kind(archive).ok_or_else(|| format!("unsupported archive type: {archive}"))?;
    if !Path::new(archive).is_file() { return Err(format!("archive not found: {archive}")); }
    let mut out = Vec::new();
    match k {
        "zip" => {
            // unzip -l rows: "  <length>  <date> <time>   <name>"; header/footer skipped.
            for line in output_of("unzip", &["-l", archive])?.lines() {
                let t = line.trim_start();
                let mut parts = t.splitn(4, char::is_whitespace).filter(|x| !x.is_empty());
                let (Some(len), Some(_d), Some(_tm)) = (parts.next(), parts.next(), parts.next()) else { continue };
                let Ok(size) = len.parse::<u64>() else { continue };
                // Name is everything after the time field, spaces kept.
                let Some(at) = t.find(|c: char| c.is_whitespace()) else { continue };
                let rest = t[at..].trim_start();
                let mut it = rest.splitn(3, char::is_whitespace).filter(|x| !x.is_empty());
                let _ = it.next(); let _ = it.next();
                if let Some(name) = it.next() {
                    let name = name.trim().to_string();
                    let kind = if name.ends_with('/') { "folder" } else { "file" };
                    out.push(PeekEntry { name, size: Some(size), kind });
                }
            }
            // unzip -l hides unix modes, so a stored symlink would look like
            // a file whose bytes are its target path. Overlay the mode
            // column from unzip -Z -l when its row count lines up exactly;
            // if it does not, kinds stay as guessed above, never invented.
            if let Ok(zinfo) = output_of("unzip", &["-Z", "-l", archive]) {
                let modes: Vec<char> = zinfo.lines().filter_map(|line| {
                    let mode = line.split_whitespace().next()?;
                    let mut chars = mode.chars();
                    let first = chars.next()?;
                    if mode.len() == 10 && "-dlbcps?".contains(first)
                        && chars.all(|c| "rwxStTs-".contains(c)) { Some(first) } else { None }
                }).collect();
                if modes.len() == out.len() {
                    for (entry, mode) in out.iter_mut().zip(modes) {
                        // '?' means the zip recorded no unix type; keep
                        // the name-based guess instead of inventing one.
                        entry.kind = match mode {
                            '-' => "file", 'd' => "folder", 'l' => "link",
                            '?' => entry.kind, _ => "other",
                        };
                    }
                }
            }
        }
        "tar" => {
            // tar -tvf rows: "<mode> <owner> <size> <date> <time> <name>[ -> target]"
            for line in output_of("tar", &["-tvf", archive])?.lines() {
                let fields: Vec<&str> = line.split_whitespace().collect();
                if fields.len() < 6 { continue; }
                // Devices print "major,minor" in the size column: that is not
                // a byte size, so keep the entry with no recorded size.
                let size = fields[2].parse::<u64>().ok();
                // Name starts after the 5th field; keep any spaces in it.
                let mut idx = 0; let mut seen = 0;
                for (i, c) in line.char_indices() {
                    if c.is_whitespace() && !line[..i].ends_with(char::is_whitespace) { seen += 1; if seen == 5 { idx = i; break; } }
                }
                if idx == 0 { continue; }
                let raw_name = line[idx..].trim();
                let name = raw_name.split(" -> ").next().unwrap_or("")
                    .split(" link to ").next().unwrap_or("").to_string();
                let kind = match fields[0].chars().next() {
                    Some('-') => "file", Some('d') => "folder",
                    Some('l') | Some('h') => "link", _ => "other",
                };
                if !name.is_empty() { out.push(PeekEntry { name, size, kind }); }
            }
        }
        "7z" => {
            let raw = output_of("7z", &["l", "-slt", archive]).or_else(|_| output_of("7zz", &["l", "-slt", archive]))?;
            let (mut name, mut size, mut kind) = (None::<String>, None::<u64>, "file");
            for line in raw.lines().chain([""]) {
                if let Some(v) = line.strip_prefix("Path = ") {
                    if let Some(n) = name.take() {
                        if n != archive && n != archive.trim_start_matches("./") { out.push(PeekEntry { name: n, size, kind }); }
                    }
                    name = Some(v.trim().to_string()); size = None; kind = "file";
                } else if let Some(v) = line.strip_prefix("Size = ") {
                    size = v.trim().parse::<u64>().ok();
                } else if line.strip_prefix("Folder = ").is_some_and(|v| v.trim() == "+") {
                    kind = "folder";
                } else if line.strip_prefix("Attributes = ").is_some_and(|v| v.trim_start().starts_with('l')) {
                    kind = "link";
                }
            }
            if let Some(n) = name {
                if n != archive && n != archive.trim_start_matches("./") { out.push(PeekEntry { name: n, size, kind }); }
            }
        }
        _ => return Err("unsupported".into()),
    }
    Ok(out)
}

/// Plain words for `largest`: B, KB, MB, GB, TB (one decimal above B).
fn human_plain(bytes: u64) -> String {
    const UNITS: [&str; 5] = ["B", "KB", "MB", "GB", "TB"];
    let mut v = bytes as f64;
    let mut u = 0;
    while v >= 1024.0 && u < UNITS.len() - 1 { v /= 1024.0; u += 1; }
    if u == 0 { return format!("{bytes} B"); }
    // Do not print "1024.0 KB": step up when rounding would reach 1024.
    if v >= 1023.95 && u < UNITS.len() - 1 { v /= 1024.0; u += 1; }
    format!("{v:.1} {}", UNITS[u])
}

fn human(bytes: u64) -> String {
    const UNITS: [&str; 5] = ["B", "KiB", "MiB", "GiB", "TiB"];
    let mut v = bytes as f64; let mut u = 0;
    while v >= 1024.0 && u < UNITS.len() - 1 { v /= 1024.0; u += 1; }
    if u == 0 { format!("{bytes} B") } else { format!("{v:.1} {}", UNITS[u]) }
}

/// Archive peek: what extraction would actually write, before writing it.
/// Read-only; unsafe entries and zip-bomb expansion are named, sizes the
/// engine does not report stay unknown (never guessed).
fn peek(archive: &str, json: bool) -> Result<(), String> {
    let list = peek_entries(archive)?;
    let packed = fs::metadata(archive).map(|m| m.len()).unwrap_or(0);
    let known: Vec<u64> = list.iter().filter_map(|e| e.size).collect();
    let total: u64 = known.iter().sum();
    let unknown = list.len() - known.len();
    let dirs = list.iter().filter(|e| e.name.ends_with('/')).count();
    let unsafe_names: Vec<&str> = list.iter().filter(|e| unsafe_entry(&e.name)).map(|e| e.name.as_str()).collect();
    let ratio = if packed > 0 { total as f64 / packed as f64 } else { 0.0 };
    let bomb = ratio >= 20.0 && total >= 10 * 1024 * 1024;
    if json {
        let mut s = format!("{{\"archive\":{},\"packed_bytes\":{},\"entries\":{},\"files\":{},\"dirs\":{},\"unpacked_bytes\":{},\"unknown_sizes\":{},\"expansion_ratio\":{:.2},\"bomb_warning\":{},\"unsafe\":[",
            json_escape(archive), packed, list.len(), list.len() - dirs, dirs, total, unknown, ratio, bomb);
        for (i, n) in unsafe_names.iter().enumerate() { if i > 0 { s.push(','); } s.push_str(&json_escape(n)); }
        s.push_str("],\"items\":[");
        for (i, e) in list.iter().enumerate() {
            if i > 0 { s.push(','); }
            s.push_str(&format!("{{\"name\":{},\"size\":{},\"unsafe\":{}}}",
                json_escape(&e.name),
                e.size.map(|v| v.to_string()).unwrap_or_else(|| "null".into()),
                unsafe_entry(&e.name)));
        }
        s.push_str("]}");
        println!("{s}");
        return Ok(());
    }
    println!("peek {archive}: {} entries ({} files, {} folders)", list.len(), list.len() - dirs, dirs);
    for e in &list {
        let size = e.size.map(human).unwrap_or_else(|| "size unknown".into());
        let flag = if unsafe_entry(&e.name) { "  UNSAFE (extract would refuse)" } else { "" };
        println!("  {:>10}  {}{}", size, e.name, flag);
    }
    println!("packed {} -> unpacked {}{} ({:.1}x)", human(packed), human(total),
        if unknown > 0 { format!(" + {unknown} unknown") } else { String::new() }, ratio);
    if bomb { println!("warning: expands {ratio:.0}x to {} -- check before extracting (possible zip bomb)", human(total)); }
    if !unsafe_names.is_empty() { println!("warning: {} unsafe entr{} -- extract will refuse this archive", unsafe_names.len(), if unsafe_names.len() == 1 { "y" } else { "ies" }); }
    Ok(())
}

/// Archive find: search entry names without extracting anything.
/// Case-insensitive substring; multi-word queries join with spaces.
/// Returns the match count so main can exit 1 when nothing matched
/// (like grep) while still printing the JSON report.
fn find_entries(archive: &str, query: &str, json: bool) -> Result<usize, String> {
    if query.trim().is_empty() { return Err("find needs text to search for".into()); }
    let list = entries(archive)?;
    let needle = query.to_lowercase();
    let hits: Vec<&String> = list.iter().filter(|e| e.to_lowercase().contains(&needle)).collect();
    if json {
        let mut s = format!("{{\"archive\":{},\"query\":{},\"entries\":{},\"matches\":[",
            json_escape(archive), json_escape(query), list.len());
        for (i, e) in hits.iter().enumerate() {
            if i > 0 { s.push(','); }
            s.push_str(&format!("{{\"name\":{},\"unsafe\":{}}}", json_escape(e), unsafe_entry(e)));
        }
        s.push_str("]}");
        println!("{s}");
    } else if hits.is_empty() {
        println!("no entries in {archive} match \"{query}\" ({} entries searched)", list.len());
    } else {
        for e in &hits {
            let flag = if unsafe_entry(e) { "  UNSAFE (extract would refuse)" } else { "" };
            println!("{e}{flag}");
        }
        println!("{} of {} entries match \"{query}\"", hits.len(), list.len());
    }
    Ok(hits.len())
}

/// Archive largest: the biggest entries first, read-only from the index.
/// Entries with no recorded size are listed separately and never ranked;
/// a stored zero is a real zero. Never extracts or writes the archive.
struct LargestReport {
    entries: usize,
    recorded: Vec<(String, u64)>,
    unrecorded: Vec<String>,
    total: u64,
}

fn largest_report(archive: &str) -> Result<LargestReport, String> {
    let list = peek_entries(archive)?;
    let entries = list.len();
    let mut recorded: Vec<(String, u64)> = list.iter()
        .filter_map(|e| e.size.map(|size| (e.name.clone(), size))).collect();
    let mut unrecorded: Vec<String> = list.iter()
        .filter(|e| e.size.is_none()).map(|e| e.name.clone()).collect();
    recorded.sort_by(|a, b| b.1.cmp(&a.1).then_with(|| a.0.cmp(&b.0)));
    unrecorded.sort();
    let total: u64 = recorded.iter().map(|(_, size)| *size).sum();
    Ok(LargestReport { entries, recorded, unrecorded, total })
}

/// The window's largest rows: same ranking as the CLI, top five, plain
/// words. An unreadable index says so plainly instead of guessing rows.
fn largest_window_text(archive: &str) -> String {
    match largest_report(archive) {
        Ok(r) => {
            let mut lines = vec![format!(
                "LARGEST (read-only, from the archive index): {} recorded of {} entries",
                human_plain(r.total), r.entries)];
            if r.recorded.is_empty() {
                lines.push("no recorded sizes to rank".to_string());
            }
            for (i, (name, size)) in r.recorded.iter().take(5).enumerate() {
                lines.push(format!("{}. {}  {}", i + 1, human_plain(*size), name));
            }
            if r.recorded.len() > 5 {
                lines.push(format!("+ {} more ranked below the top 5", r.recorded.len() - 5));
            }
            if !r.unrecorded.is_empty() {
                lines.push(format!("no recorded size (not ranked): {} entr{}",
                    r.unrecorded.len(), if r.unrecorded.len() == 1 { "y" } else { "ies" }));
            }
            lines.join("\n")
        }
        Err(e) => format!("LARGEST unavailable: {e} (nothing extracted, nothing changed)"),
    }
}

fn largest(archive: &str, count: usize, json: bool) -> Result<(), String> {
    let r = largest_report(archive)?;
    let shown = count.min(r.recorded.len());
    if json {
        let mut s = format!("{{\"archive\":{},\"entries\":{},\"recorded\":{},\"shown\":{},\"unknown_sizes\":{},\"total_bytes\":{},\"rows\":[",
            json_escape(archive), r.entries, r.recorded.len(), shown,
            r.unrecorded.len(), r.total);
        for (i, (name, size)) in r.recorded.iter().take(count).enumerate() {
            if i > 0 { s.push(','); }
            s.push_str(&format!("{{\"rank\":{},\"name\":{},\"size\":{}}}",
                i + 1, json_escape(name), size));
        }
        s.push_str("],\"unrecorded\":[");
        for (i, n) in r.unrecorded.iter().enumerate() {
            if i > 0 { s.push(','); }
            s.push_str(&json_escape(n));
        }
        s.push_str("]}");
        println!("{s}");
        return Ok(());
    }
    let limited = if shown < r.recorded.len() { format!(" (showing {shown} of {})", r.recorded.len()) } else { String::new() };
    println!("largest entries in {archive}: {} entries, {} recorded{limited}", r.entries, human_plain(r.total));
    for (i, (name, size)) in r.recorded.iter().take(count).enumerate() {
        println!("  {:>2}. {:>9}  {}", i + 1, human_plain(*size), name);
    }
    if !r.unrecorded.is_empty() {
        println!("no recorded size (not ranked): {} entr{}",
            r.unrecorded.len(), if r.unrecorded.len() == 1 { "y" } else { "ies" });
        for n in &r.unrecorded { println!("  {n}"); }
    }
    Ok(())
}

fn parse_count(s: &str) -> Option<usize> {
    if s.is_empty() || !s.chars().all(|c| c.is_ascii_digit()) { return None; }
    let n = s.parse::<usize>().ok()?;
    if n == 0 { None } else { Some(n) }
}

/// SHA-256, std-only (no new dependency for one card). Streaming, so a
/// big entry never has to sit in memory whole.
struct Sha256 { state: [u32; 8], buf: [u8; 64], buf_len: usize, total: u64 }

const SHA256_K: [u32; 64] = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

impl Sha256 {
    fn new() -> Self {
        Sha256 {
            state: [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                    0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19],
            buf: [0; 64], buf_len: 0, total: 0,
        }
    }
    fn block(&mut self, block: &[u8]) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([block[i * 4], block[i * 4 + 1], block[i * 4 + 2], block[i * 4 + 3]]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16].wrapping_add(s0).wrapping_add(w[i - 7]).wrapping_add(s1);
        }
        let [mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut h] = self.state;
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let t1 = h.wrapping_add(s1).wrapping_add(ch).wrapping_add(SHA256_K[i]).wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let t2 = s0.wrapping_add(maj);
            h = g; g = f; f = e; e = d.wrapping_add(t1);
            d = c; c = b; b = a; a = t1.wrapping_add(t2);
        }
        for (slot, v) in self.state.iter_mut().zip([a, b, c, d, e, f, g, h]) {
            *slot = slot.wrapping_add(v);
        }
    }
    fn update(&mut self, mut data: &[u8]) {
        self.total = self.total.wrapping_add(data.len() as u64);
        if self.buf_len > 0 {
            let take = (64 - self.buf_len).min(data.len());
            self.buf[self.buf_len..self.buf_len + take].copy_from_slice(&data[..take]);
            self.buf_len += take;
            data = &data[take..];
            if self.buf_len == 64 { let full = self.buf; self.block(&full); self.buf_len = 0; }
        }
        while data.len() >= 64 { self.block(&data[..64]); data = &data[64..]; }
        if !data.is_empty() {
            self.buf[..data.len()].copy_from_slice(data);
            self.buf_len = data.len();
        }
    }
    fn finish(mut self) -> String {
        let bit_len = self.total.wrapping_mul(8);
        self.update(&[0x80]);
        while self.buf_len != 56 { self.update(&[0]); }
        // Append the length without counting it in total.
        let len_bytes = bit_len.to_be_bytes();
        self.buf[56..64].copy_from_slice(&len_bytes);
        let full = self.buf;
        self.block(&full);
        self.state.iter().map(|v| format!("{v:08x}")).collect()
    }
}

fn sha256_of_reader<R: Read>(mut reader: R) -> Result<(String, u64), String> {
    let mut hasher = Sha256::new();
    let mut chunk = [0u8; 8192];
    let mut bytes = 0u64;
    loop {
        let n = reader.read(&mut chunk).map_err(|e| format!("cannot read entry bytes: {e}"))?;
        if n == 0 { break; }
        hasher.update(&chunk[..n]);
        bytes += n as u64;
    }
    Ok((hasher.finish(), bytes))
}

/// Stream one entry's bytes to stdout through its engine and hash them.
/// Nothing is written to disk, so an unsafe entry name is flagged on the
/// card but cannot escape anywhere. `occurrence` is the 1-based index of
/// this entry among same-named entries (tar can pick one; zip/7z cannot,
/// so their duplicates are skipped by the caller instead).
fn hash_entry(archive: &str, entry: &str, occurrence: usize) -> Result<(String, u64), String> {
    let k = kind(archive).ok_or_else(|| format!("unsupported archive type: {archive}"))?;
    // unzip treats its file argument as a pattern; escape the wildcards
    // so a name like "star*file.txt" hashes only itself.
    let pattern: String = entry.chars().flat_map(|c| {
        if "\\*?[]".contains(c) { vec!['\\', c] } else { vec![c] }
    }).collect();
    let occurrence_arg = format!("--occurrence={occurrence}");
    let (bin, args): (&str, Vec<&str>) = match k {
        "zip" => ("unzip", vec!["-p", archive, &pattern]),
        "tar" => ("tar", vec!["-xOf", archive, &occurrence_arg, "--", entry]),
        _ => ("7z", vec!["e", "-so", archive, entry]),
    };
    let spawn = |bin: &str| Command::new(bin).args(&args)
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::piped())
        .spawn();
    let mut child = match spawn(bin) {
        Ok(c) => c,
        Err(_) if bin == "7z" => spawn("7zz").map_err(|e| format!("cannot run 7z: {e}"))?,
        Err(e) => return Err(format!("cannot run {bin}: {e}")),
    };
    let stdout = child.stdout.take().ok_or("cannot read entry bytes")?;
    let hashed = sha256_of_reader(stdout);
    let out = child.wait_with_output().map_err(|e| format!("cannot run {bin}: {e}"))?;
    if !out.status.success() {
        return Err(format!("{bin}: {}", String::from_utf8_lossy(&out.stderr).trim()));
    }
    hashed
}

/// One row of a checksum card, owned so verify can reuse it.
struct ChecksumRow { name: String, kind: &'static str, size: Option<u64>, sha: Option<String>, duplicate: bool }

/// Hash the archive itself plus every hashable file entry. Read-only.
fn checksum_rows(archive: &str) -> Result<(String, u64, Vec<ChecksumRow>), String> {
    let list = peek_entries(archive)?;
    let file = fs::File::open(archive).map_err(|e| format!("cannot read {archive}: {e}"))?;
    let (archive_sha, packed) = sha256_of_reader(file)?;
    let mut rows = Vec::new();
    for (i, entry) in list.iter().enumerate() {
        let same_name = list.iter().filter(|e| e.name == entry.name).count();
        let duplicate = same_name > 1;
        let occurrence = list[..=i].iter().filter(|e| e.name == entry.name).count();
        let sha = if entry.kind != "file" || (duplicate && kind(archive) != Some("tar")) {
            None
        } else {
            let (sha, bytes) = hash_entry(archive, &entry.name, occurrence)?;
            if let Some(size) = entry.size {
                if bytes != size {
                    return Err(format!("entry '{}' streamed {bytes} bytes but the archive records {size}; refusing to print a checksum card", entry.name));
                }
            }
            Some(sha)
        };
        rows.push(ChecksumRow { name: entry.name.clone(), kind: entry.kind, size: entry.size, sha, duplicate });
    }
    Ok((archive_sha, packed, rows))
}

/// Archive checksum card: SHA-256 of the archive itself plus every file
/// entry, so whoever receives the archive can verify it without
/// extracting first. Read-only. Folders, links and other non-files are
/// named but not hashed (a link's stored bytes are its target path, not
/// content); zip/7z entries sharing one name are named but not hashed
/// either, since those engines cannot stream just one of them. A hashed
/// byte count that disagrees with the recorded size fails the card
/// instead of printing a hash nobody should trust.
fn checksums(archive: &str, json: bool) -> Result<(), String> {
    let (archive_sha, packed, rows) = checksum_rows(archive)?;
    let hashed = rows.iter().filter(|r| r.sha.is_some()).count();
    if json {
        let mut s = format!("{{\"archive\":{},\"archive_sha256\":{},\"packed_bytes\":{},\"entries\":{},\"hashed\":{},\"skipped\":{},\"items\":[",
            json_escape(archive), json_escape(&archive_sha), packed, rows.len(), hashed, rows.len() - hashed);
        for (i, r) in rows.iter().enumerate() {
            if i > 0 { s.push(','); }
            s.push_str(&format!("{{\"name\":{},\"kind\":{},\"size\":{},\"sha256\":{},\"unsafe\":{},\"duplicate\":{}}}",
                json_escape(&r.name), json_escape(r.kind),
                r.size.map(|v| v.to_string()).unwrap_or_else(|| "null".into()),
                r.sha.as_deref().map(json_escape).unwrap_or_else(|| "null".into()),
                unsafe_entry(&r.name), r.duplicate));
        }
        s.push_str("]}");
        println!("{s}");
        return Ok(());
    }
    println!("# checksum card for {archive} ({} packed)", human(packed));
    println!("# archive sha256: {archive_sha}");
    for r in &rows {
        match &r.sha {
            Some(sha) => {
                let flag = if unsafe_entry(&r.name) { "  # UNSAFE (extract would refuse)" } else { "" };
                println!("{sha}  {}{flag}", r.name);
            }
            None if r.duplicate && r.kind == "file" =>
                println!("# duplicate name, not hashed separately: {}", r.name),
            None => println!("# {} not hashed: {}", r.kind, r.name),
        }
    }
    println!("# {hashed} of {} entries hashed; nothing was extracted", rows.len());
    Ok(())
}

/// Compare two archives entry by entry: what was added, removed, or
/// changed between an old archive and a new one, by real SHA-256 where
/// entries can be hashed (same rules as `checksums`). Read-only,
/// nothing extracted. Entries that cannot be hashed (folders, links,
/// zip/7z duplicate names) compare by kind and recorded size, and the
/// summary says how many compared that way instead of pretending a
/// hash check happened. Duplicate names compare occurrence by
/// occurrence. Returns Ok(true) when identical, Ok(false) on any
/// difference, matching `verify`'s exit codes.
fn diff_archives(old: &str, new: &str, json: bool) -> Result<bool, String> {
    let (_, _, old_rows) = checksum_rows(old)?;
    let (_, _, new_rows) = checksum_rows(new)?;
    // Group by name, keeping occurrence order within each name.
    fn grouped<'a>(rows: &'a [ChecksumRow]) -> Vec<(&'a str, Vec<&'a ChecksumRow>)> {
        let mut groups: Vec<(&str, Vec<&ChecksumRow>)> = Vec::new();
        for r in rows {
            match groups.iter_mut().find(|(n, _)| *n == r.name) {
                Some((_, v)) => v.push(r),
                None => groups.push((&r.name, vec![r])),
            }
        }
        groups
    }
    let old_groups = grouped(&old_rows);
    let new_groups = grouped(&new_rows);
    let mut added: Vec<String> = Vec::new();
    let mut removed: Vec<String> = Vec::new();
    let mut changed: Vec<(String, Option<u64>, Option<u64>, Option<String>, Option<String>, String)> = Vec::new();
    let mut unchanged = 0usize;
    let mut unhashed = 0usize;
    let label = |name: &str, occ: usize, total: usize| {
        if total > 1 { format!("{name} (occurrence {})", occ + 1) } else { name.to_string() }
    };
    for (name, olds) in &old_groups {
        let news: &[&ChecksumRow] = new_groups.iter()
            .find(|(n, _)| n == name).map(|(_, v)| v.as_slice()).unwrap_or(&[]);
        for (i, o) in olds.iter().enumerate() {
            match news.get(i) {
                None => removed.push(label(name, i, olds.len())),
                Some(n) => {
                    let hashed = o.sha.is_some() && n.sha.is_some();
                    if !hashed { unhashed += 1; }
                    let differs = o.kind != n.kind
                        || (hashed && o.sha != n.sha)
                        || (!hashed && o.size != n.size);
                    if differs {
                        let why = if o.kind != n.kind {
                            format!("kind {} -> {}", o.kind, n.kind)
                        } else if hashed {
                            "content changed".to_string()
                        } else {
                            "size changed (not hashed)".to_string()
                        };
                        changed.push((label(name, i, olds.len().max(news.len())),
                            o.size, n.size, o.sha.clone(), n.sha.clone(), why));
                    } else {
                        unchanged += 1;
                    }
                }
            }
        }
    }
    for (name, news) in &new_groups {
        let old_len = old_groups.iter()
            .find(|(n, _)| n == name).map(|(_, v)| v.len()).unwrap_or(0);
        for i in old_len..news.len() {
            added.push(label(name, i, news.len()));
        }
    }
    added.sort(); removed.sort();
    changed.sort_by(|a, b| a.0.cmp(&b.0));
    let identical = added.is_empty() && removed.is_empty() && changed.is_empty();
    if json {
        let names = |v: &[String]| v.iter().map(|n| json_escape(n)).collect::<Vec<_>>().join(",");
        let mut s = format!("{{\"old\":{},\"new\":{},\"identical\":{},\"added\":[{}],\"removed\":[{}],\"changed\":[",
            json_escape(old), json_escape(new), identical, names(&added), names(&removed));
        for (i, (name, os, ns, osha, nsha, why)) in changed.iter().enumerate() {
            if i > 0 { s.push(','); }
            s.push_str(&format!("{{\"name\":{},\"old_size\":{},\"new_size\":{},\"old_sha256\":{},\"new_sha256\":{},\"why\":{}}}",
                json_escape(name),
                os.map(|v| v.to_string()).unwrap_or_else(|| "null".into()),
                ns.map(|v| v.to_string()).unwrap_or_else(|| "null".into()),
                osha.as_deref().map(json_escape).unwrap_or_else(|| "null".into()),
                nsha.as_deref().map(json_escape).unwrap_or_else(|| "null".into()),
                json_escape(why)));
        }
        s.push_str(&format!("],\"unchanged\":{},\"compared_without_hash\":{}}}", unchanged, unhashed));
        println!("{s}");
        return Ok(identical);
    }
    println!("# diff {old} -> {new}");
    for n in &added { println!("+ {n}"); }
    for n in &removed { println!("- {n}"); }
    for (name, os, ns, _, _, why) in &changed {
        match (os, ns) {
            (Some(a), Some(b)) if a != b => println!("~ {name} ({why}, {} -> {})", human(*a), human(*b)),
            _ => println!("~ {name} ({why})"),
        }
    }
    if identical {
        println!("# no differences: {unchanged} entries identical; nothing was extracted");
    } else {
        println!("# {} added, {} removed, {} changed, {unchanged} unchanged; nothing was extracted",
            added.len(), removed.len(), changed.len());
    }
    if unhashed > 0 {
        println!("# {unhashed} entries compared by kind/size only (folders, links, or duplicate names are not hashed)");
    }
    Ok(identical)
}

/// Find identical content stored more than once in one archive, by real
/// SHA-256 (same hashing rules as `checksums`). Read-only: nothing is
/// extracted or removed, it only reports. Wasted bytes count every copy
/// past the first, so keeping one copy would free that much unpacked
/// space (the packed archive may compress duplicates away already, so
/// this is unpacked waste, said plainly). Entries that cannot be hashed
/// (folders, links, zip/7z duplicate names) are counted and disclosed,
/// never guessed into a group. Empty files do group together, with
/// zero waste. Finding duplicates is a report, not an error: exit 0.
struct DuplicatesReport {
    entries: usize,
    hashed: usize,
    not_hashed: usize,
    groups: Vec<(String, Option<u64>, Vec<String>)>,
    extra: usize,
    total_wasted: u64,
    waste_unknown: bool,
}

fn duplicates_wasted(size: Option<u64>, copies: usize) -> Option<u64> {
    size.map(|v| v * (copies as u64 - 1))
}

fn duplicates_report(archive: &str) -> Result<DuplicatesReport, String> {
    let (_, _, rows) = checksum_rows(archive)?;
    let hashed = rows.iter().filter(|r| r.sha.is_some()).count();
    let not_hashed = rows.len() - hashed;
    // Group hashed rows by hash, keeping first-seen order for now.
    let mut groups: Vec<(String, Option<u64>, Vec<String>)> = Vec::new();
    for r in &rows {
        if let Some(sha) = &r.sha {
            match groups.iter_mut().find(|(g, _, _)| g == sha) {
                Some((_, _, names)) => names.push(r.name.clone()),
                None => groups.push((sha.clone(), r.size, vec![r.name.clone()])),
            }
        }
    }
    let mut groups: Vec<_> = groups.into_iter().filter(|(_, _, n)| n.len() > 1).collect();
    for (_, _, names) in &mut groups { names.sort(); }
    groups.sort_by(|a, b| {
        duplicates_wasted(b.1, b.2.len()).unwrap_or(0)
            .cmp(&duplicates_wasted(a.1, a.2.len()).unwrap_or(0))
            .then_with(|| a.2[0].cmp(&b.2[0]))
    });
    let extra: usize = groups.iter().map(|(_, _, n)| n.len() - 1).sum();
    let total_wasted: u64 = groups.iter()
        .filter_map(|(_, s, n)| duplicates_wasted(*s, n.len())).sum();
    let waste_unknown = groups.iter().any(|(_, s, _)| s.is_none());
    Ok(DuplicatesReport {
        entries: rows.len(), hashed, not_hashed, groups, extra,
        total_wasted, waste_unknown,
    })
}

/// The window's duplicates rows: same groups as the CLI, top five,
/// plain words. Only run when the DUPLICATES button asks -- hashing
/// reads every file, so opening an archive never pays for it.
fn duplicates_window_text(archive: &str) -> String {
    match duplicates_report(archive) {
        Ok(r) => {
            let mut lines = vec![format!(
                "DUPLICATES (read-only, hashed on request): {} group{}, {} extra {}, {} unpacked wasted",
                r.groups.len(), if r.groups.len() == 1 { "" } else { "s" },
                r.extra, if r.extra == 1 { "copy" } else { "copies" },
                human_plain(r.total_wasted))];
            if r.groups.is_empty() {
                lines.push(format!("no duplicate content: {} hashed files all differ", r.hashed));
            }
            for (_, size, names) in r.groups.iter().take(5) {
                let each = size.map(|v| format!(", {} each", human_plain(v))).unwrap_or_default();
                lines.push(format!("= {} ({} copies{each})", names[0], names.len()));
                for n in names[1..].iter().take(3) { lines.push(format!("  = {n}")); }
                if names.len() > 4 {
                    lines.push(format!("  + {} more copies of this one", names.len() - 4));
                }
            }
            if r.groups.len() > 5 {
                lines.push(format!("+ {} more groups below the top 5", r.groups.len() - 5));
            }
            if r.waste_unknown {
                lines.push("some groups have no recorded size, so wasted is a floor, not exact".to_string());
            }
            if r.not_hashed > 0 {
                lines.push(format!("{} entries were not hashed and cannot be checked", r.not_hashed));
            }
            lines.join("\n")
        }
        Err(e) => format!("DUPLICATES unavailable: {e} (nothing extracted, nothing changed)"),
    }
}

fn duplicates(archive: &str, json: bool) -> Result<(), String> {
    let r = duplicates_report(archive)?;
    let (hashed, not_hashed, groups, extra, total_wasted, waste_unknown) =
        (r.hashed, r.not_hashed, &r.groups, r.extra, r.total_wasted, r.waste_unknown);
    let wasted = duplicates_wasted;
    if json {
        let mut out = format!("{{\"archive\":{},\"entries\":{},\"hashed\":{},\"not_hashed\":{},\"duplicate_groups\":{},\"extra_copies\":{},\"wasted_bytes\":{},\"waste_unknown\":{},\"groups\":[",
            json_escape(archive), r.entries, hashed, not_hashed, groups.len(), extra, total_wasted, waste_unknown);
        for (i, (sha, size, names)) in groups.iter().enumerate() {
            if i > 0 { out.push(','); }
            out.push_str(&format!("{{\"sha256\":{},\"size\":{},\"copies\":{},\"wasted_bytes\":{},\"names\":[{}]}}",
                json_escape(sha),
                size.map(|v| v.to_string()).unwrap_or_else(|| "null".into()),
                names.len(),
                wasted(*size, names.len()).map(|v| v.to_string()).unwrap_or_else(|| "null".into()),
                names.iter().map(|n| json_escape(n)).collect::<Vec<_>>().join(",")));
        }
        out.push_str("]}");
        println!("{out}");
        return Ok(());
    }
    println!("# duplicates in {archive}");
    for (_, size, names) in groups {
        let each = size.map(|v| format!(", {} each", human(v))).unwrap_or_default();
        let waste = wasted(*size, names.len())
            .map(|v| format!(", {} wasted", human(v)))
            .unwrap_or_else(|| ", wasted unknown (no recorded size)".into());
        println!("= {} ({} copies{each}{waste})", names[0], names.len());
        for n in &names[1..] { println!("  = {n}"); }
    }
    if groups.is_empty() {
        println!("# no duplicate content: {hashed} hashed files all differ; nothing was extracted or removed");
    } else {
        println!("# {} duplicate {}, {extra} extra {}, {} unpacked wasted if one copy of each is kept; nothing was extracted or removed",
            groups.len(), if groups.len() == 1 { "group" } else { "groups" },
            if extra == 1 { "copy" } else { "copies" }, human(total_wasted));
        if waste_unknown {
            println!("# some groups have no recorded size, so the wasted total is a floor, not exact");
        }
    }
    if not_hashed > 0 {
        println!("# {not_hashed} entries were not hashed (folders, links, or duplicate names) and cannot be checked for duplicates");
    }
    Ok(())
}

struct CardRow { name: String, sha: Option<String>, note: String }

fn is_sha256(s: &str) -> bool {
    s.len() == 64 && s.chars().all(|c| c.is_ascii_hexdigit())
}

/// Parse a text checksum card as printed by `checksums` (a plain
/// sha256sum-style list also works; it just has no archive hash line).
/// Anything that is not a card is refused by line, never guessed at.
fn parse_card(text: &str, card: &str) -> Result<(Option<String>, Vec<CardRow>), String> {
    if text.trim_start().starts_with('{') {
        return Err(format!("{card} looks like a --json card; save the plain text card from `checksums <archive>` and verify against that"));
    }
    let mut archive_sha: Option<String> = None;
    let mut rows: Vec<CardRow> = Vec::new();
    for (n, raw) in text.lines().enumerate() {
        let line = raw.trim_end();
        if line.trim().is_empty() { continue; }
        if let Some(rest) = line.strip_prefix("# archive sha256: ") {
            let sha = rest.trim().to_lowercase();
            if !is_sha256(&sha) { return Err(format!("{card} line {}: archive hash is not a SHA-256", n + 1)); }
            if archive_sha.is_some() { return Err(format!("{card} line {}: second archive hash line", n + 1)); }
            archive_sha = Some(sha);
        } else if let Some(name) = line.strip_prefix("# duplicate name, not hashed separately: ") {
            if name.is_empty() { return Err(format!("{card} line {}: duplicate row with no name", n + 1)); }
            rows.push(CardRow { name: name.to_string(), sha: None, note: "duplicate".into() });
        } else if line.starts_with("# ") && line.contains(" not hashed: ") {
            let (note, name) = line[2..].split_once(" not hashed: ").unwrap();
            if name.is_empty() || note.contains(' ') {
                return Err(format!("{card} line {}: not a checksum card row", n + 1));
            }
            rows.push(CardRow { name: name.to_string(), sha: None, note: note.to_string() });
        } else if line.starts_with('#') {
            continue; // card header/footer and other comments
        } else {
            let Some((sha, name)) = line.split_once("  ") else {
                return Err(format!("{card} line {}: not a checksum card row (want '<sha256>  <name>')", n + 1));
            };
            let sha = sha.trim().to_lowercase();
            let name = name.strip_suffix("  # UNSAFE (extract would refuse)").unwrap_or(name);
            if !is_sha256(&sha) || name.is_empty() {
                return Err(format!("{card} line {}: not a checksum card row (want '<sha256>  <name>')", n + 1));
            }
            rows.push(CardRow { name: name.to_string(), sha: Some(sha), note: String::new() });
        }
    }
    if archive_sha.is_none() && rows.is_empty() {
        return Err(format!("{card} is not a checksum card (no archive hash, no entry rows)"));
    }
    Ok((archive_sha, rows))
}

/// Verify an archive against a saved checksum card: the receiver half
/// of `checksums`. Read-only, nothing extracted. Every difference is
/// named -- archive itself changed, entry changed/missing/extra, or an
/// entry the card could not hash that now hashes (or the reverse).
/// Returns Ok(true) on a match, Ok(false) on any mismatch; a malformed
/// card is Err with exit code 2, other failures exit 1.
fn verify(archive: &str, card: &str, json: bool) -> Result<bool, (i32, String)> {
    let text = fs::read_to_string(card)
        .map_err(|e| (1, format!("cannot read card {card}: {e}")))?;
    let (card_archive_sha, card_rows) = parse_card(&text, card).map_err(|e| (2, e))?;
    let (archive_sha, _packed, rows) = checksum_rows(archive).map_err(|e| (1, e))?;
    let mut problems: Vec<String> = Vec::new();
    if let Some(want) = &card_archive_sha {
        if *want != archive_sha {
            problems.push(format!("archive itself differs from the card (card {}..., now {}...)",
                &want[..12], &archive_sha[..12]));
        }
    }
    let mut used = vec![false; rows.len()];
    let mut hashed = 0usize;
    for want in &card_rows {
        // Prefer an exact name+hash match so reordered tar duplicates
        // still verify; fall back to the first unused same-name row.
        let pick = rows.iter().enumerate()
            .find(|(i, r)| !used[*i] && r.name == want.name && want.sha.is_some() && r.sha == want.sha)
            .or_else(|| rows.iter().enumerate().find(|(i, r)| !used[*i] && r.name == want.name))
            .map(|(i, _)| i);
        let Some(i) = pick else {
            problems.push(format!("missing from archive: {}", want.name));
            continue;
        };
        used[i] = true;
        let got = &rows[i];
        match (&want.sha, &got.sha) {
            (Some(w), Some(g)) => {
                hashed += 1;
                if w != g { problems.push(format!("changed since the card: {}", want.name)); }
            }
            (Some(_), None) => problems.push(format!(
                "card hashed it but it cannot be hashed now ({}): {}", got.kind, want.name)),
            (None, Some(_)) => problems.push(format!(
                "card did not hash it ({}) but the archive now hashes it: {}", want.note, want.name)),
            (None, None) => {
                let now_note = if got.duplicate && got.kind == "file" { "duplicate" } else { got.kind };
                if want.note != now_note {
                    problems.push(format!("entry kind changed (card {}, now {}): {}",
                        want.note, now_note, want.name));
                }
            }
        }
    }
    for (i, r) in rows.iter().enumerate() {
        if !used[i] { problems.push(format!("not on the card: {}", r.name)); }
    }
    let ok = problems.is_empty();
    if json {
        let mut s = format!("{{\"archive\":{},\"card\":{},\"ok\":{},\"archive_checked\":{},\"entries\":{},\"hashed\":{},\"problems\":[",
            json_escape(archive), json_escape(card), ok, card_archive_sha.is_some(),
            card_rows.len(), hashed);
        for (i, p) in problems.iter().enumerate() {
            if i > 0 { s.push(','); }
            s.push_str(&json_escape(p));
        }
        s.push_str("]}");
        println!("{s}");
    } else if ok {
        let archive_note = if card_archive_sha.is_some() { "archive and entries" } else { "entries only (card has no archive hash)" };
        println!("verified: {archive} matches {card} ({archive_note}; {} entries, {hashed} hashed; nothing was extracted)",
            card_rows.len());
    } else {
        for p in &problems { println!("MISMATCH: {p}"); }
        println!("not verified: {} problem(s) against {card}; nothing was extracted", problems.len());
    }
    Ok(ok)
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

fn edit_distance(a: &str, b: &str) -> usize {
    let a: Vec<char> = a.chars().collect();
    let b: Vec<char> = b.chars().collect();
    let mut prev: Vec<usize> = (0..=b.len()).collect();
    let mut cur = vec![0usize; b.len() + 1];
    for (i, ca) in a.iter().enumerate() {
        cur[0] = i + 1;
        for (j, cb) in b.iter().enumerate() {
            let cost = if ca == cb { 0 } else { 1 };
            cur[j + 1] = (prev[j + 1] + 1).min(cur[j] + 1).min(prev[j] + cost);
        }
        std::mem::swap(&mut prev, &mut cur);
    }
    prev[b.len()]
}

fn close_names(list: &[String], target: &str) -> Vec<String> {
    let t = target.to_lowercase();
    let base = Path::new(target).file_name().and_then(|s| s.to_str()).unwrap_or(target).to_lowercase();
    let mut scored: Vec<(usize, &String)> = Vec::new();
    for e in list {
        let el = e.to_lowercase();
        let eb = Path::new(e).file_name().and_then(|s| s.to_str()).unwrap_or(e).to_lowercase();
        let mut score = edit_distance(&t, &el).min(edit_distance(&base, &eb));
        let fuzzy = el.contains(&t) || t.contains(&el)
            || (!base.is_empty() && (eb.contains(&base) || base.contains(&eb)));
        if fuzzy { score = score.min(2); }
        let limit = (target.chars().count().max(e.chars().count()) / 3).max(2);
        if fuzzy || score <= limit { scored.push((score, e)); }
    }
    scored.sort_by_key(|(s, _)| *s);
    scored.into_iter().take(3).map(|(_, e)| e.clone()).collect()
}

/// True when the path or any existing prefix of it is a symlink.
fn path_has_symlink(path: &Path) -> bool {
    let mut cur = PathBuf::new();
    for comp in path.components() {
        cur.push(comp.as_os_str());
        if let Ok(md) = fs::symlink_metadata(&cur) {
            if md.file_type().is_symlink() { return true; }
        }
    }
    false
}

fn unique_temp_dir() -> Result<PathBuf, String> {
    let base = env::temp_dir();
    let pid = std::process::id();
    for n in 0..1000u32 {
        let p = base.join(format!("flarium-archive-{pid}-{n}"));
        match fs::create_dir(&p) {
            Ok(()) => return Ok(p),
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(e) => return Err(format!("cannot create temp dir {}: {e}", p.display())),
        }
    }
    Err("cannot create a temporary directory".into())
}

fn copy_tree(src: &Path, dst: &Path) -> Result<(), String> {
    fs::create_dir_all(dst).map_err(|e| format!("cannot create {}: {e}", dst.display()))?;
    let rd = fs::read_dir(src).map_err(|e| format!("cannot read {}: {e}", src.display()))?;
    for item in rd.flatten() {
        let p = item.path();
        let md = fs::symlink_metadata(&p).map_err(|e| format!("cannot stat {}: {e}", p.display()))?;
        if md.file_type().is_symlink() {
            return Err(format!("refused symlink entry '{}'", p.display()));
        }
        let to = dst.join(item.file_name());
        if md.is_dir() {
            copy_tree(&p, &to)?;
        } else {
            fs::copy(&p, &to).map_err(|e| format!("cannot write {}: {e}", to.display()))?;
        }
    }
    Ok(())
}

/// Extract one named entry. Keeps the entry's directory path when dest is a
/// directory; a file-like dest (no trailing slash, not an existing directory)
/// writes a single file to that exact path. Reuses the full-extract safety
/// check and refuses to write through a symlink.
fn extract_only_into(archive: &str, entry: &str, dest: &str, force_dir: Option<bool>) -> Result<String, String> {
    let k = kind(archive).ok_or_else(|| format!("unsupported archive type: {archive}"))?;
    if unsafe_entry(entry) {
        return Err(format!("refused unsafe path '{}' in {}", entry, archive));
    }
    let list = guard(archive)?;
    let matched = list.iter().find(|e| e.as_str() == entry)
        .or_else(|| {
            let want = entry.strip_prefix("./").unwrap_or(entry);
            list.iter().find(|e| e.as_str() == want || e.strip_prefix("./") == Some(want))
        })
        .cloned();
    let Some(actual) = matched else {
        let close = close_names(&list, entry);
        if close.is_empty() {
            return Err(format!("no entry '{}' in {} ({} entries)", entry, archive, list.len()));
        }
        return Err(format!("no entry '{}' in {}; close names: {}", entry, archive, close.join(", ")));
    };
    if unsafe_entry(&actual) {
        return Err(format!("refused unsafe path '{}' in {}", actual, archive));
    }
    let dir_entry = actual.ends_with('/') || actual.ends_with('\\');
    let dest_dir = dir_entry || force_dir.unwrap_or_else(|| dest.ends_with('/') || Path::new(dest).is_dir());
    let final_path = if dest_dir { PathBuf::from(dest).join(&actual) } else { PathBuf::from(dest) };
    if path_has_symlink(Path::new(dest)) || path_has_symlink(&final_path) {
        return Err(format!("refused to write through a symlink: {}", final_path.display()));
    }
    let tmp = unique_temp_dir()?;
    let tmp_s = tmp.display().to_string();
    let extracted = match k {
        "zip" => run_engine("unzip", &["-n", archive, &actual, "-d", &tmp_s]),
        "tar" => run_engine("tar", &["-xf", archive, "-C", &tmp_s, "--", &actual]),
        "7z" => run_7z(&["x", "-y", &format!("-o{tmp_s}"), archive, &actual]),
        _ => Err("unsupported".into()),
    };
    let result = extracted.and_then(|()| {
        let src = tmp.join(&actual);
        let md = fs::symlink_metadata(&src)
            .map_err(|e| format!("entry '{}' was not extracted: {e}", actual))?;
        if md.file_type().is_symlink() {
            return Err(format!("refused symlink entry '{}'", actual));
        }
        if dest_dir {
            if let Some(parent) = final_path.parent() {
                fs::create_dir_all(parent).map_err(|e| format!("cannot create {}: {e}", parent.display()))?;
            }
            if md.is_dir() {
                copy_tree(&src, &final_path)?;
            } else {
                fs::copy(&src, &final_path).map_err(|e| format!("cannot write {}: {e}", final_path.display()))?;
            }
        } else {
            if md.is_dir() {
                return Err(format!("entry '{}' is a directory; give a destination directory", actual));
            }
            if let Some(parent) = final_path.parent() {
                if !parent.as_os_str().is_empty() {
                    fs::create_dir_all(parent).map_err(|e| format!("cannot create {}: {e}", parent.display()))?;
                }
            }
            fs::copy(&src, &final_path).map_err(|e| format!("cannot write {}: {e}", final_path.display()))?;
        }
        Ok(final_path.display().to_string())
    });
    let _ = fs::remove_dir_all(&tmp);
    result
}

fn extract_only(archive: &str, entry: &str, dest: &str) -> Result<String, String> {
    extract_only_into(archive, entry, dest, None)
}

fn writable_kind(path: &str) -> Option<&'static str> {
    let lower = path.to_lowercase();
    if lower.ends_with(".zip") { Some("zip") }
    else if lower.ends_with(".7z") { Some("7z") }
    else if lower.ends_with(".tar.gz") || lower.ends_with(".tgz") { Some("tar.gz") }
    else if lower.ends_with(".tar.xz") || lower.ends_with(".txz") { Some("tar.xz") }
    else if lower.ends_with(".tar") { Some("tar") }
    else { None }
}

fn norm_entry(entry: &str) -> String {
    let mut s = entry.replace('\\', "/");
    while let Some(rest) = s.strip_prefix("./") { s = rest.to_string(); }
    while s.ends_with('/') { s.pop(); }
    s
}

fn run_in(bin: &str, args: &[&str], dir: &Path) -> Result<(), String> {
    match Command::new(bin).args(args).current_dir(dir).output() {
        Ok(o) if o.status.success() => Ok(()),
        Ok(o) => Err(format!("{bin} exited {}: {}", o.status.code().unwrap_or(1),
            String::from_utf8_lossy(&o.stderr).trim())),
        Err(e) => Err(format!("cannot run {bin}: {e}")),
    }
}

fn run_7z_in(args: &[&str], dir: &Path) -> Result<(), String> {
    let mut last = String::new();
    for bin in ["7z", "7zz"] {
        match Command::new(bin).args(args).current_dir(dir).output() {
            Ok(o) if o.status.success() => return Ok(()),
            Ok(o) => last = format!("{bin} exited {}: {}", o.status.code().unwrap_or(1),
                String::from_utf8_lossy(&o.stderr).trim()),
            Err(e) => last = format!("cannot run {bin}: {e}"),
        }
    }
    Err(last)
}

fn plan_entries(name: &str, src: &Path, out: &mut Vec<String>) -> Result<(), String> {
    if unsafe_entry(name) { return Err(format!("refused unsafe entry name '{}'", name)); }
    let md = fs::symlink_metadata(src).map_err(|e| format!("cannot stat {}: {e}", src.display()))?;
    if md.file_type().is_symlink() { return Err(format!("refused symlink input '{}'", src.display())); }
    out.push(name.to_string());
    if md.is_dir() {
        let mut children: Vec<PathBuf> = fs::read_dir(src)
            .map_err(|e| format!("cannot read {}: {e}", src.display()))?
            .flatten().map(|e| e.path()).collect();
        children.sort();
        for p in children {
            let child = p.file_name().and_then(|s| s.to_str())
                .ok_or_else(|| format!("unsupported file name in {}", p.display()))?;
            plan_entries(&format!("{name}/{child}"), &p, out)?;
        }
    }
    Ok(())
}

fn unique_temp_archive(archive: &Path, tag: &str) -> Result<PathBuf, String> {
    let parent = archive.parent().filter(|p| !p.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."));
    let fname = archive.file_name().and_then(|s| s.to_str())
        .ok_or_else(|| format!("unsupported archive name: {}", archive.display()))?;
    let pid = std::process::id();
    for n in 0..1000u32 {
        let p = parent.join(format!(".flarium-{tag}-{pid}-{n}-{fname}"));
        if !p.exists() { return Ok(p); }
    }
    Err("cannot create a temporary archive name".into())
}

fn remove_any(path: &Path) -> Result<(), String> {
    match fs::symlink_metadata(path) {
        Ok(md) if md.is_dir() && !md.file_type().is_symlink() => {
            fs::remove_dir_all(path).map_err(|e| format!("cannot remove {}: {e}", path.display()))
        }
        Ok(_) => fs::remove_file(path).map_err(|e| format!("cannot remove {}: {e}", path.display())),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
        Err(e) => Err(format!("cannot stat {}: {e}", path.display())),
    }
}

/// Add files or folders to an existing archive. Works on a temp copy in the
/// archive's folder, checks the copy by listing it, then swaps it in with one
/// rename. Any failure leaves the original untouched and deletes the copy.
fn add_to_archive(archive: &str, paths: &[String], replace: bool) -> Result<(), String> {
    if paths.is_empty() { return Err("add needs at least one path".into()); }
    let k = writable_kind(archive).ok_or_else(|| format!(
        "add: unsupported archive type: {archive} (can write zip, tar, tar.gz, tar.xz, 7z)"))?;
    let given = Path::new(archive);
    if !given.is_file() { return Err(format!("archive not found: {archive}")); }
    let abs = if given.is_absolute() { given.to_path_buf() } else {
        env::current_dir().map_err(|e| format!("cannot read current directory: {e}"))?.join(given)
    };

    // Check every input name and path before touching the archive or a temp file.
    let mut inputs: Vec<(String, PathBuf)> = Vec::new();
    let mut planned: Vec<String> = Vec::new();
    let mut folder_prefixes: Vec<String> = Vec::new();
    for p in paths {
        let pp = Path::new(p);
        let md = fs::symlink_metadata(pp).map_err(|_| format!("input path not found: {p}"))?;
        if md.file_type().is_symlink() { return Err(format!("refused symlink input '{}'", p)); }
        let name = pp.file_name().and_then(|s| s.to_str())
            .ok_or_else(|| format!("refused unsafe entry name for input '{p}'"))?;
        if name.is_empty() || name == "." || name == ".." || unsafe_entry(name) {
            return Err(format!("refused unsafe entry name '{}'", name));
        }
        if inputs.iter().any(|(b, _)| b == name) {
            return Err(format!("duplicate entry name '{name}' from input paths"));
        }
        plan_entries(name, pp, &mut planned)?;
        if md.is_dir() { folder_prefixes.push(format!("{name}/")); }
        inputs.push((name.to_string(), pp.to_path_buf()));
    }
    let planned_norm: Vec<String> = planned.iter().map(|e| norm_entry(e)).collect();

    let existing = entries(archive)?;
    let mut conflicts: Vec<String> = Vec::new();
    for e in &existing {
        let ne = norm_entry(e);
        let hit = planned_norm.iter().any(|n| *n == ne)
            || folder_prefixes.iter().any(|pre| ne.starts_with(pre.as_str()));
        if hit { conflicts.push(e.clone()); }
    }
    if !conflicts.is_empty() && !replace {
        return Err(format!("entry '{}' already exists in {} (use --replace to replace it)",
            norm_entry(&conflicts[0]), archive));
    }

    let work = unique_temp_dir()?;
    let temp = unique_temp_archive(&abs, "add")?;
    let temp_s = temp.display().to_string();
    let result = (|| -> Result<(), String> {
        let stage = work.join("stage");
        fs::create_dir(&stage).map_err(|e| format!("cannot create {}: {e}", stage.display()))?;
        for (name, src) in &inputs {
            let dst = stage.join(name);
            let md = fs::symlink_metadata(src)
                .map_err(|e| format!("cannot stat {}: {e}", src.display()))?;
            if md.is_dir() {
                copy_tree(src, &dst)?;
            } else {
                fs::copy(src, &dst).map_err(|e| format!("cannot copy {}: {e}", src.display()))?;
            }
        }

        let tree = work.join("tree");
        if k == "tar" || k == "tar.gz" || k == "tar.xz" {
            guard(archive)?;
            fs::create_dir(&tree).map_err(|e| format!("cannot create {}: {e}", tree.display()))?;
            run_engine("tar", &["-xf", archive, "-C", &tree.display().to_string()])?;
            for c in &conflicts {
                let rel = norm_entry(c);
                if rel.is_empty() || unsafe_entry(&rel) { continue; }
                let target = tree.join(&rel);
                if target.starts_with(&tree) { remove_any(&target)?; }
            }
            for (name, _) in &inputs {
                let src = stage.join(name);
                let dst = tree.join(name);
                let md = fs::symlink_metadata(&src)
                    .map_err(|e| format!("cannot stat {}: {e}", src.display()))?;
                if md.is_dir() { copy_tree(&src, &dst)?; }
                else { fs::copy(&src, &dst).map_err(|e| format!("cannot copy {}: {e}", src.display()))?; }
            }
            let mut names: Vec<String> = fs::read_dir(&tree)
                .map_err(|e| format!("cannot read {}: {e}", tree.display()))?
                .flatten().filter_map(|e| e.file_name().to_str().map(|s| s.to_string()))
                .collect();
            names.sort();
            let flag = match k { "tar.gz" => "-czf", "tar.xz" => "-cJf", _ => "-cf" };
            let tree_s = tree.display().to_string();
            let mut args: Vec<&str> = vec![flag, &temp_s, "-C", &tree_s, "--"];
            for n in &names { args.push(n.as_str()); }
            run_engine("tar", &args)?;
        } else {
            fs::copy(&abs, &temp).map_err(|e| format!("cannot copy {archive}: {e}"))?;
            let names: Vec<&str> = inputs.iter().map(|(n, _)| n.as_str()).collect();
            if k == "zip" {
                if replace && !conflicts.is_empty() {
                    let mut args: Vec<&str> = vec!["-d", &temp_s];
                    for c in &conflicts { args.push(c.as_str()); }
                    run_engine("zip", &args)?;
                }
                let mut args: Vec<&str> = vec!["-r", &temp_s];
                for n in &names { args.push(n); }
                run_in("zip", &args, &stage)?;
            } else {
                if replace && !conflicts.is_empty() {
                    let mut args: Vec<&str> = vec!["d", "-y", &temp_s];
                    for c in &conflicts { args.push(c.as_str()); }
                    run_7z_in(&args, &stage)?;
                }
                let mut args: Vec<&str> = vec!["a", "-y", &temp_s];
                for n in &names { args.push(n); }
                run_7z_in(&args, &stage)?;
            }
        }

        let after = entries(&temp_s)?;
        let after_norm: Vec<String> = after.iter().map(|e| norm_entry(e)).collect();
        for e in &planned_norm {
            if !after_norm.iter().any(|n| n == e) {
                return Err(format!("added entry '{e}' is missing from the checked copy"));
            }
        }
        for c in &conflicts {
            let n = norm_entry(c);
            if !planned_norm.iter().any(|p| *p == n) && after_norm.iter().any(|a| *a == n) {
                return Err(format!("replaced entry '{n}' is still in the checked copy"));
            }
        }
        fs::rename(&temp, &abs).map_err(|e| format!("cannot replace {archive}: {e}"))?;
        Ok(())
    })();
    if result.is_err() { let _ = fs::remove_file(&temp); }
    let _ = fs::remove_dir_all(&work);
    result
}

struct RemoveOutcome {
    removed: Vec<String>,
    remaining: usize,
}

/// Remove named entries from an existing archive. Copies the archive to a temp
/// file in the same folder, removes the entries there, lists the copy to prove
/// the entries are gone and the rest is still present, then swaps it in with
/// one rename. Missing entries are all named and refused before any copy is
/// made. Emptying the archive needs --allow-empty. The original is never
/// written in place, and any failure leaves it untouched.
fn remove_from_archive(archive: &str, names: &[String], allow_empty: bool) -> Result<RemoveOutcome, String> {
    if names.is_empty() { return Err("remove needs at least one entry name".into()); }
    let k = writable_kind(archive).ok_or_else(|| format!(
        "remove: unsupported archive type: {archive} (can write zip, tar, tar.gz, tar.xz, 7z)"))?;
    let given = Path::new(archive);
    if !given.is_file() { return Err(format!("archive not found: {archive}")); }
    let abs = if given.is_absolute() { given.to_path_buf() } else {
        env::current_dir().map_err(|e| format!("cannot read current directory: {e}"))?.join(given)
    };

    // Match every requested name before touching the archive or a temp file.
    let existing = entries(archive)?;
    let mut resolved: Vec<String> = Vec::new();
    let mut missing: Vec<String> = Vec::new();
    for name in names {
        if unsafe_entry(name) {
            return Err(format!("refused unsafe entry name '{}'", name));
        }
        let want = norm_entry(name);
        if want.is_empty() { return Err(format!("refused unsafe entry name '{}'", name)); }
        match existing.iter().find(|e| norm_entry(e) == want) {
            Some(e) => {
                if !resolved.contains(e) { resolved.push(e.clone()); }
            }
            None => {
                if !missing.iter().any(|m| norm_entry(m) == want) { missing.push(name.clone()); }
            }
        }
    }
    if !missing.is_empty() {
        let mut detail = String::new();
        for m in &missing {
            let close = close_names(&existing, m);
            if !close.is_empty() {
                detail.push_str(&format!("; close names for '{}': {}", m, close.join(", ")));
            }
        }
        return Err(format!("missing {} in {}: {}{}",
            if missing.len() == 1 { "entry" } else { "entries" },
            archive, missing.join(", "), detail));
    }

    // A named folder takes its contents with it; a named file takes only itself.
    let wanted_norm: Vec<String> = resolved.iter().map(|e| norm_entry(e)).collect();
    let affected: Vec<String> = existing.iter().filter(|e| {
        let n = norm_entry(e);
        wanted_norm.iter().any(|r| n == *r || n.starts_with(&format!("{r}/")))
    }).cloned().collect();
    let remaining = existing.len() - affected.len();
    if remaining == 0 && !allow_empty {
        return Err(format!(
            "refused to empty {archive}: all {} entr{} would be removed (use --allow-empty)",
            existing.len(), if existing.len() == 1 { "y" } else { "ies" }));
    }

    let work = unique_temp_dir()?;
    let temp = unique_temp_archive(&abs, "remove")?;
    let temp_s = temp.display().to_string();
    let result = (|| -> Result<(), String> {
        if k == "tar" || k == "tar.gz" || k == "tar.xz" {
            guard(archive)?;
            let tree = work.join("tree");
            fs::create_dir(&tree).map_err(|e| format!("cannot create {}: {e}", tree.display()))?;
            run_engine("tar", &["-xf", archive, "-C", &tree.display().to_string()])?;
            for e in &resolved {
                let rel = norm_entry(e);
                if rel.is_empty() || unsafe_entry(&rel) {
                    return Err(format!("refused unsafe entry name '{}'", e));
                }
                let target = tree.join(&rel);
                if target.starts_with(&tree) { remove_any(&target)?; }
            }
            let mut top: Vec<String> = fs::read_dir(&tree)
                .map_err(|e| format!("cannot read {}: {e}", tree.display()))?
                .flatten().filter_map(|e| e.file_name().to_str().map(|s| s.to_string()))
                .collect();
            top.sort();
            let flag = match k { "tar.gz" => "-czf", "tar.xz" => "-cJf", _ => "-cf" };
            let tree_s = tree.display().to_string();
            if top.is_empty() {
                run_engine("tar", &[flag, &temp_s, "--files-from", "/dev/null"])?;
            } else {
                let mut args: Vec<&str> = vec![flag, &temp_s, "-C", &tree_s, "--"];
                for n in &top { args.push(n.as_str()); }
                run_engine("tar", &args)?;
            }
        } else {
            let affected_raw: Vec<&str> = affected.iter().map(|s| s.as_str()).collect();
            if k == "zip" && remaining == 0 {
                // zip -d rejects deleting the last entry; write a valid empty zip.
                let empty_zip: [u8; 22] = [0x50, 0x4b, 0x05, 0x06,
                    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];
                fs::write(&temp, empty_zip).map_err(|e| format!("cannot write {temp_s}: {e}"))?;
            } else {
                fs::copy(&abs, &temp).map_err(|e| format!("cannot copy {archive}: {e}"))?;
            }
            if k == "zip" {
                if remaining > 0 {
                    let mut args: Vec<&str> = vec!["-d", &temp_s];
                    for c in &affected_raw { args.push(c); }
                    run_in("zip", &args, &work)?;
                }
            } else {
                let mut args: Vec<&str> = vec!["d", "-y", &temp_s];
                for c in &affected_raw { args.push(c); }
                run_7z_in(&args, &work)?;
            }
        }

        let after = entries(&temp_s)?;
        let after_norm: Vec<String> = after.iter().map(|e| norm_entry(e)).collect();
        let affected_norm: Vec<String> = affected.iter().map(|e| norm_entry(e)).collect();
        for e in &affected_norm {
            if after_norm.iter().any(|n| n == e) {
                return Err(format!("removed entry '{e}' is still in the checked copy"));
            }
        }
        for e in &existing {
            let n = norm_entry(e);
            if affected_norm.iter().any(|a| *a == n) { continue; }
            if !after_norm.iter().any(|a| *a == n) {
                return Err(format!("entry '{n}' is missing from the checked copy"));
            }
        }
        fs::rename(&temp, &abs).map_err(|e| format!("cannot replace {archive}: {e}"))?;
        Ok(())
    })();
    if result.is_err() { let _ = fs::remove_file(&temp); }
    let _ = fs::remove_dir_all(&work);
    result?;
    Ok(RemoveOutcome { removed: resolved, remaining })
}

struct RenameOutcome { from: String, to: String }

/// Rename one entry inside an existing archive. The archive is unpacked to a
/// temp tree (traversal-guarded, links refused rather than silently
/// rewritten), the entry is renamed there, a fresh archive is written to a
/// temp file in the archive's folder and listed to prove the new name is
/// present, the old name is gone and everything else survived; only then is
/// it swapped in with one rename. The original is never written in place,
/// so any failure leaves it untouched. A folder rename carries its contents.
fn rename_in_archive(archive: &str, old: &str, new: &str) -> Result<RenameOutcome, String> {
    let k = writable_kind(archive).ok_or_else(|| format!(
        "rename: unsupported archive type: {archive} (can write zip, tar, tar.gz, tar.xz, 7z)"))?;
    let given = Path::new(archive);
    if !given.is_file() { return Err(format!("archive not found: {archive}")); }
    let abs = if given.is_absolute() { given.to_path_buf() } else {
        env::current_dir().map_err(|e| format!("cannot read current directory: {e}"))?.join(given)
    };
    for name in [old, new] {
        if unsafe_entry(name) || norm_entry(name).is_empty()
            || norm_entry(name).split('/').any(|c| c.is_empty() || c == ".") {
            return Err(format!("refused unsafe entry name '{}'", name));
        }
    }
    let old_norm = norm_entry(old);
    let new_norm = norm_entry(new);
    if old_norm == new_norm {
        return Err(format!("entry '{old_norm}' already has that name"));
    }
    if new_norm.starts_with(&format!("{old_norm}/")) {
        return Err(format!("refused to rename '{old_norm}' into itself ('{new_norm}')"));
    }

    // Match and check everything before touching the archive or a temp file.
    let existing = guard(archive)?;
    let Some(resolved) = existing.iter().find(|e| norm_entry(e) == old_norm).cloned() else {
        let close = close_names(&existing, old);
        if close.is_empty() {
            return Err(format!("no entry '{old}' in {archive} ({} entries)", existing.len()));
        }
        return Err(format!("no entry '{old}' in {archive}; close names: {}", close.join(", ")));
    };
    let mut seen: Vec<String> = Vec::new();
    for e in &existing {
        let n = norm_entry(e);
        if seen.contains(&n) {
            return Err(format!("refused: duplicate entry '{n}' in {archive}; rename would collapse it"));
        }
        seen.push(n.clone());
        if n == new_norm || n.starts_with(&format!("{new_norm}/")) {
            return Err(format!("entry '{new_norm}' already exists in {archive}"));
        }
        // The new name's parent must not be an existing file entry.
        if new_norm.starts_with(&format!("{n}/")) && !e.ends_with('/') && n != old_norm {
            // A folder entry may lack a trailing slash (7z); only refuse
            // when nothing lives under it, i.e. it is really a file.
            let has_children = existing.iter().any(|x| norm_entry(x).starts_with(&format!("{n}/")));
            if !has_children {
                return Err(format!("entry '{n}' is a file in {archive}; cannot rename into it"));
            }
        }
    }
    for e in peek_entries(archive)? {
        if e.kind != "file" && e.kind != "folder" {
            return Err(format!(
                "refused: entry '{}' is a {}; rename would rewrite it", e.name, e.kind));
        }
    }

    let work = unique_temp_dir()?;
    let temp = unique_temp_archive(&abs, "rename")?;
    let temp_s = temp.display().to_string();
    let result = (|| -> Result<(), String> {
        let tree = work.join("tree");
        fs::create_dir(&tree).map_err(|e| format!("cannot create {}: {e}", tree.display()))?;
        let tree_s = tree.display().to_string();
        match k {
            "zip" => run_in("unzip", &["-n", archive, "-d", &tree_s], &work)?,
            "7z" => run_7z_in(&["x", "-y", &format!("-o{tree_s}"), archive], &work)?,
            _ => run_engine("tar", &["-xf", archive, "-C", &tree_s])?,
        }
        let src = tree.join(&old_norm);
        let md = fs::symlink_metadata(&src)
            .map_err(|e| format!("entry '{old_norm}' was not unpacked: {e}"))?;
        if md.file_type().is_symlink() {
            return Err(format!("refused symlink entry '{old_norm}'"));
        }
        let dst = tree.join(&new_norm);
        if let Some(parent) = dst.parent() {
            fs::create_dir_all(parent)
                .map_err(|e| format!("cannot create {}: {e}", parent.display()))?;
        }
        fs::rename(&src, &dst)
            .map_err(|e| format!("cannot rename '{old_norm}' to '{new_norm}': {e}"))?;
        // Prune folders the rename emptied, so no hollow old path remains.
        let mut parent = src.parent().map(|p| p.to_path_buf());
        while let Some(dir) = parent {
            if dir == tree { break; }
            if fs::remove_dir(&dir).is_err() { break; }
            parent = dir.parent().map(|p| p.to_path_buf());
        }

        let mut top: Vec<String> = fs::read_dir(&tree)
            .map_err(|e| format!("cannot read {}: {e}", tree.display()))?
            .flatten().filter_map(|e| e.file_name().to_str().map(|s| s.to_string()))
            .collect();
        top.sort();
        if top.is_empty() { return Err("rename left the archive empty".into()); }
        match k {
            "zip" => {
                let mut args: Vec<&str> = vec!["-r", &temp_s];
                for n in &top { args.push(n.as_str()); }
                run_in("zip", &args, &tree)?;
            }
            "7z" => {
                let mut args: Vec<&str> = vec!["a", "-y", &temp_s];
                for n in &top { args.push(n.as_str()); }
                run_7z_in(&args, &tree)?;
            }
            _ => {
                let flag = match k { "tar.gz" => "-czf", "tar.xz" => "-cJf", _ => "-cf" };
                let mut args: Vec<&str> = vec![flag, &temp_s, "-C", &tree_s, "--"];
                for n in &top { args.push(n.as_str()); }
                run_engine("tar", &args)?;
            }
        }

        // Prove the checked copy: every expected name present, old name
        // gone, and nothing beyond expected names + their folder entries.
        let expected: Vec<String> = existing.iter().map(|e| {
            let n = norm_entry(e);
            if n == old_norm { new_norm.clone() }
            else if let Some(rest) = n.strip_prefix(&format!("{old_norm}/")) {
                format!("{new_norm}/{rest}")
            } else { n }
        }).collect();
        let after: Vec<String> = entries(&temp_s)?.iter().map(|e| norm_entry(e)).collect();
        for e in &expected {
            // A pruned empty folder is the one expected name allowed to
            // vanish; it is an ancestor of the old name, never the entry.
            let pruned = old_norm.starts_with(&format!("{e}/"));
            if !pruned && !after.contains(e) {
                return Err(format!("entry '{e}' is missing from the checked copy"));
            }
        }
        if after.iter().any(|n| n == &old_norm || n.starts_with(&format!("{old_norm}/"))) {
            return Err(format!("old entry '{old_norm}' is still in the checked copy"));
        }
        for n in &after {
            let known = expected.contains(n)
                || expected.iter().any(|e| e.starts_with(&format!("{n}/")));
            if !known {
                return Err(format!("unexpected entry '{n}' in the checked copy"));
            }
        }
        fs::rename(&temp, &abs).map_err(|e| format!("cannot replace {archive}: {e}"))?;
        Ok(())
    })();
    if result.is_err() { let _ = fs::remove_file(&temp); }
    let _ = fs::remove_dir_all(&work);
    result?;
    let _ = resolved;
    Ok(RenameOutcome { from: old_norm, to: new_norm })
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

/// Parse a part size: plain bytes, or K/M/G (1024-based, optional B/iB).
fn parse_part_size(raw: &str) -> Option<u64> {
    let upper = raw.trim().to_uppercase();
    let (digits, mult) = if let Some(d) = upper.strip_suffix("KIB").or_else(|| upper.strip_suffix("KB")).or_else(|| upper.strip_suffix('K')) {
        (d, 1024u64)
    } else if let Some(d) = upper.strip_suffix("MIB").or_else(|| upper.strip_suffix("MB")).or_else(|| upper.strip_suffix('M')) {
        (d, 1024 * 1024)
    } else if let Some(d) = upper.strip_suffix("GIB").or_else(|| upper.strip_suffix("GB")).or_else(|| upper.strip_suffix('G')) {
        (d, 1024 * 1024 * 1024)
    } else { (upper.as_str(), 1) };
    let n: u64 = digits.trim().parse().ok()?;
    let bytes = n.checked_mul(mult)?;
    if bytes == 0 { None } else { Some(bytes) }
}

struct SplitPart { name: String, size: u64, sha: String }

/// Split an archive into stick-sized parts plus a rejoin card. The
/// original is only read; existing parts/cards are never overwritten,
/// and a failure removes the parts this run created.
fn split_archive(archive: &str, part_size: u64, out_dir: Option<&str>) -> Result<(String, Vec<SplitPart>, u64, String), String> {
    kind(archive).ok_or_else(|| format!("unsupported archive type: {archive}"))?;
    let src = Path::new(archive);
    if !src.is_file() { return Err(format!("archive not found: {archive}")); }
    let base = src.file_name().and_then(|n| n.to_str()).ok_or("archive has no file name")?.to_string();
    let dir = match out_dir {
        Some(d) => { let p = PathBuf::from(d); if !p.is_dir() { return Err(format!("output folder not found: {d}")); } p }
        None => src.parent().filter(|p| !p.as_os_str().is_empty()).map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from(".")),
    };
    let total = fs::metadata(src).map_err(|e| format!("cannot read {archive}: {e}"))?.len();
    let count = total.div_ceil(part_size).max(1);
    if count > 9999 { return Err(format!("that size needs {count} parts (max 9999); pick a bigger part size")); }
    let card_name = format!("{base}.split.json");
    let part_names: Vec<String> = (1..=count).map(|i| format!("{base}.part{i:03}")).collect();
    for name in part_names.iter().chain([&card_name]) {
        if dir.join(name).exists() { return Err(format!("refusing to overwrite {}", dir.join(name).display())); }
    }
    let mut input = fs::File::open(src).map_err(|e| format!("cannot read {archive}: {e}"))?;
    let mut whole = Sha256::new();
    let mut parts: Vec<SplitPart> = Vec::new();
    let mut written: Vec<PathBuf> = Vec::new();
    let mut result: Result<(), String> = Ok(());
    for name in &part_names {
        let path = dir.join(name);
        let mut out = match fs::OpenOptions::new().write(true).create_new(true).open(&path) {
            Ok(f) => { written.push(path.clone()); f }
            Err(e) => { result = Err(format!("cannot create {}: {e}", path.display())); break; }
        };
        let mut hasher = Sha256::new();
        let mut left = part_size;
        let mut size = 0u64;
        let mut buf = [0u8; 8192];
        while left > 0 {
            let want = left.min(buf.len() as u64) as usize;
            match input.read(&mut buf[..want]) {
                Ok(0) => break,
                Ok(n) => {
                    if let Err(e) = out.write_all(&buf[..n]) { result = Err(format!("cannot write {}: {e}", path.display())); break; }
                    hasher.update(&buf[..n]); whole.update(&buf[..n]);
                    left -= n as u64; size += n as u64;
                }
                Err(e) => { result = Err(format!("cannot read {archive}: {e}")); break; }
            }
        }
        if result.is_err() { break; }
        parts.push(SplitPart { name: name.clone(), size, sha: hasher.finish() });
    }
    if let Err(e) = result {
        for p in &written { let _ = fs::remove_file(p); }
        return Err(e);
    }
    let archive_sha = whole.finish();
    let mut card = format!("{{\n  \"archive\": {},\n  \"archive_sha256\": {},\n  \"size\": {},\n  \"part_size\": {},\n  \"parts\": [\n",
        json_escape(&base), json_escape(&archive_sha), total, part_size);
    for (i, p) in parts.iter().enumerate() {
        card.push_str(&format!("    {{\"name\": {}, \"size\": {}, \"sha256\": {}}}{}\n",
            json_escape(&p.name), p.size, json_escape(&p.sha), if i + 1 == parts.len() { "" } else { "," }));
    }
    card.push_str("  ]\n}\n");
    let card_path = dir.join(&card_name);
    match fs::OpenOptions::new().write(true).create_new(true).open(&card_path)
        .and_then(|mut f| f.write_all(card.as_bytes())) {
        Ok(()) => Ok((card_path.display().to_string(), parts, total, archive_sha)),
        Err(e) => {
            for p in &written { let _ = fs::remove_file(p); }
            Err(format!("cannot write {}: {e}", card_path.display()))
        }
    }
}

fn json_num(raw: &str, key: &str) -> Option<u64> {
    let needle = format!("\"{key}\"");
    let mut rest = raw.find(&needle)? + needle.len();
    let b = raw.as_bytes();
    while rest < b.len() && (b[rest] == b' ' || b[rest] == b':' || b[rest] == b'\t') { rest += 1; }
    let start = rest;
    while rest < b.len() && b[rest].is_ascii_digit() { rest += 1; }
    if rest == start { None } else { raw[start..rest].parse().ok() }
}

/// Rejoin parts named by a split card. Every part is size- and
/// hash-checked, the joined bytes must match the card's archive hash,
/// and the output appears by rename only after all of that passes.
/// Existing outputs are never overwritten. Returns (out, bytes).
fn join_parts(card: &str, out: Option<&str>) -> Result<(String, u64), (i32, String)> {
    let raw = fs::read_to_string(card).map_err(|e| (1, format!("cannot read card {card}: {e}")))?;
    let bad = |m: &str| (2, format!("malformed split card {card}: {m}"));
    let base = json_field(&raw, "archive").filter(|s| !s.is_empty()).ok_or_else(|| bad("no archive name"))?;
    if base.contains('/') || base.contains('\\') || base == "." || base == ".." {
        return Err(bad("archive name is not a plain file name"));
    }
    let want_sha = json_field(&raw, "archive_sha256").ok_or_else(|| bad("no archive_sha256"))?;
    let want_size = json_num(&raw, "size").ok_or_else(|| bad("no size"))?;
    let parts_at = raw.find("\"parts\"").ok_or_else(|| bad("no parts list"))?;
    let mut parts: Vec<SplitPart> = Vec::new();
    for seg in raw[parts_at..].split("{\"name\"").skip(1) {
        let seg = format!("{{\"name\"{seg}");
        let name = json_field(&seg, "name").ok_or_else(|| bad("a part has no name"))?;
        if name.contains('/') || name.contains('\\') || name == "." || name == ".." || name.is_empty() {
            return Err(bad("a part name is not a plain file name"));
        }
        if parts.iter().any(|p: &SplitPart| p.name == name) { return Err(bad("duplicate part name")); }
        let size = json_num(&seg, "size").ok_or_else(|| bad("a part has no size"))?;
        let sha = json_field(&seg, "sha256").ok_or_else(|| bad("a part has no sha256"))?;
        parts.push(SplitPart { name, size, sha });
    }
    if parts.is_empty() { return Err(bad("parts list is empty")); }
    if parts.iter().map(|p| p.size).sum::<u64>() != want_size {
        return Err(bad("part sizes do not add up to the archive size"));
    }
    let dir = Path::new(card).parent().filter(|p| !p.as_os_str().is_empty())
        .map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from("."));
    let out_path = out.map(PathBuf::from).unwrap_or_else(|| dir.join(&base));
    if out_path.exists() { return Err((1, format!("refusing to overwrite {}", out_path.display()))); }
    let tmp_path = out_path.with_extension(format!("joining-{}", std::process::id()));
    if tmp_path.exists() { return Err((1, format!("refusing to overwrite {}", tmp_path.display()))); }
    let mut joined = match fs::OpenOptions::new().write(true).create_new(true).open(&tmp_path) {
        Ok(f) => f,
        Err(e) => return Err((1, format!("cannot create {}: {e}", tmp_path.display()))),
    };
    let mut whole = Sha256::new();
    let mut total = 0u64;
    let mut failure: Option<(i32, String)> = None;
    for part in &parts {
        let path = dir.join(&part.name);
        let mut file = match fs::File::open(&path) {
            Ok(f) => f,
            Err(_) => { failure = Some((1, format!("missing part: {}", path.display()))); break; }
        };
        let mut hasher = Sha256::new();
        let mut buf = [0u8; 8192];
        loop {
            match file.read(&mut buf) {
                Ok(0) => break,
                Ok(n) => {
                    hasher.update(&buf[..n]); whole.update(&buf[..n]); total += n as u64;
                    if let Err(e) = joined.write_all(&buf[..n]) {
                        failure = Some((1, format!("cannot write {}: {e}", tmp_path.display()))); break;
                    }
                }
                Err(e) => { failure = Some((1, format!("cannot read {}: {e}", path.display()))); break; }
            }
        }
        if failure.is_some() { break; }
        if hasher.finish() != part.sha {
            failure = Some((1, format!("part {} does not match its card hash; nothing joined", part.name)));
            break;
        }
    }
    drop(joined);
    if failure.is_none() && (total != want_size || whole.finish() != want_sha) {
        failure = Some((1, "joined bytes do not match the card; nothing joined".into()));
    }
    if let Some(e) = failure {
        let _ = fs::remove_file(&tmp_path);
        return Err(e);
    }
    fs::rename(&tmp_path, &out_path)
        .map_err(|e| { let _ = fs::remove_file(&tmp_path); (1, format!("cannot finish {}: {e}", out_path.display())) })?;
    Ok((out_path.display().to_string(), total))
}

fn usage() {
    println!("flarium-archive {VERSION} -- Flair Archive\n\
usage: flarium-archive [--window [archive]]\n\
       flarium-archive open <archive>\n\
       flarium-archive list <archive>\n\
       flarium-archive peek <archive> [--json]\n\
       flarium-archive find <archive> <text...> [--json]\n\
       flarium-archive largest <archive> [n] [--json]\n\
       flarium-archive checksums <archive> [--json]\n\
       flarium-archive verify <archive> <card> [--json]\n\
       flarium-archive diff <old-archive> <new-archive> [--json]\n\
       flarium-archive duplicates <archive> [--json]\n\
       flarium-archive split <archive> --size <bytes|KB|MB|GB> [--out <dir>] [--json]\n\
       flarium-archive join <card.split.json> [--out <path>] [--json]\n\
       flarium-archive extract <archive> [dest]\n\
       flarium-archive extract <archive> --only <entry> [dest]\n\
       flarium-archive create <out.zip|out.tar.gz|out.7z> <paths...>\n\
       flarium-archive add <archive> <paths...> [--replace]\n\
       flarium-archive remove <archive> <entry...> [--allow-empty] [--json]\n\
       flarium-archive rename <archive> <entry> <new-name> [--json]\n\
       flarium-archive --version\n\
With an archive, the window shows its entries and extracts the whole archive or a selected entry.");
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
            s.push_str(&format!("],\"largest\":{},\"duplicates\":{}}}",
                json_escape(&largest_window_text(path)),
                json_escape("DUPLICATES: not checked yet -- hashing reads every file, so it only runs when you press DUPLICATES")));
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
            let entry = json_field(raw, "entry").filter(|e| !e.is_empty());
            let dest = json_field(raw, "dest").unwrap_or_else(|| {
                let p = PathBuf::from(&path);
                let parent = p.parent().unwrap_or(Path::new("."));
                let stem = p.file_name().and_then(|s| s.to_str()).unwrap_or("archive");
                parent.join(format!("{}-extracted", stem)).display().to_string()
            });
            match entry {
                Some(entry) => match extract_only_into(&path, &entry, &dest, Some(true)) {
                    Ok(target) => { println!("extracted {entry} from {path} -> {target}"); 0 }
                    Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
                },
                None => match extract(&path, &dest) {
                    Ok(()) => { println!("extracted {path} -> {dest}"); 0 }
                    Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
                },
            }
        }
        "largest" => {
            let Some(path) = json_field(raw, "path") else { eprintln!("flarium-archive: largest needs a path"); return 2; };
            match largest(&path, 10, false) {
                Ok(()) => 0,
                Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
            }
        }
        "duplicates" => {
            let Some(path) = json_field(raw, "path") else { eprintln!("flarium-archive: duplicates needs a path"); return 2; };
            println!("{}", duplicates_window_text(&path));
            0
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
        Some("peek") => match args.get(1) {
            Some(path) => match peek(path, args.iter().any(|a| a == "--json")) {
                Ok(()) => 0,
                Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
            },
            None => { eprintln!("flarium-archive: peek needs an archive"); 2 }
        },
        Some("find") => match args.get(1) {
            Some(path) => {
                let json = args.iter().any(|a| a == "--json");
                let query = args[2..].iter().filter(|a| *a != "--json").cloned().collect::<Vec<_>>().join(" ");
                if query.trim().is_empty() { eprintln!("flarium-archive: find needs text to search for"); 2 }
                else { match find_entries(path, &query, json) {
                    Ok(0) => 1,
                    Ok(_) => 0,
                    Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
                } }
            },
            None => { eprintln!("flarium-archive: find needs an archive and text"); 2 }
        },
        Some("largest") => {
            let Some(path) = args.get(1) else { eprintln!("flarium-archive: largest needs an archive"); exit(2); };
            if path.starts_with("--") { eprintln!("flarium-archive: largest: unknown option: {path}"); exit(2); }
            let mut count: Option<usize> = None;
            let mut json = false;
            let mut code = 0;
            for a in &args[2..] {
                if a == "--json" { json = true; }
                else if a.starts_with("--") {
                    eprintln!("flarium-archive: largest: unknown option: {a}"); code = 2; break;
                } else if count.is_some() {
                    eprintln!("flarium-archive: largest takes one archive and an optional count, got extra word '{a}'"); code = 2; break;
                } else {
                    match parse_count(a) {
                        Some(n) => count = Some(n),
                        None => { eprintln!("flarium-archive: largest: bad count '{a}' (want a whole number from 1 up)"); code = 2; break; }
                    }
                }
            }
            if code != 0 { code } else {
                match largest(path, count.unwrap_or(10), json) {
                    Ok(()) => 0,
                    Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
                }
            }
        },
        Some("checksums") => match args.get(1) {
            Some(path) => match checksums(path, args.iter().any(|a| a == "--json")) {
                Ok(()) => 0,
                Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
            },
            None => { eprintln!("flarium-archive: checksums needs an archive"); 2 }
        },
        Some("verify") => {
            let json = args.iter().any(|a| a == "--json");
            let positional: Vec<&String> = args[1..].iter().filter(|a| *a != "--json").collect();
            if args[1..].iter().any(|a| a.starts_with("--") && *a != "--json") {
                eprintln!("flarium-archive: verify takes --json only"); 2
            } else if positional.len() != 2 {
                eprintln!("flarium-archive: verify needs an archive and a checksum card"); 2
            } else {
                match verify(positional[0], positional[1], json) {
                    Ok(true) => 0,
                    Ok(false) => 1,
                    Err((code, e)) => { eprintln!("flarium-archive: {e}"); code }
                }
            }
        },
        Some("diff") => {
            let json = args.iter().any(|a| a == "--json");
            let positional: Vec<&String> = args[1..].iter().filter(|a| *a != "--json").collect();
            if args[1..].iter().any(|a| a.starts_with("--") && *a != "--json") {
                eprintln!("flarium-archive: diff takes --json only"); 2
            } else if positional.len() != 2 {
                eprintln!("flarium-archive: diff needs an old archive and a new archive"); 2
            } else {
                match diff_archives(positional[0], positional[1], json) {
                    Ok(true) => 0,
                    Ok(false) => 1,
                    Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
                }
            }
        },
        Some("duplicates") => {
            let json = args.iter().any(|a| a == "--json");
            let positional: Vec<&String> = args[1..].iter().filter(|a| *a != "--json").collect();
            if args[1..].iter().any(|a| a.starts_with("--") && *a != "--json") {
                eprintln!("flarium-archive: duplicates takes --json only"); 2
            } else if positional.len() != 1 {
                eprintln!("flarium-archive: duplicates needs one archive"); 2
            } else {
                match duplicates(positional[0], json) {
                    Ok(()) => 0,
                    Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
                }
            }
        },
        Some("split") => {
            let mut size: Option<u64> = None;
            let mut out_dir: Option<String> = None;
            let mut json = false;
            let mut archive: Option<String> = None;
            let mut code = 0;
            let mut i = 1;
            while i < args.len() {
                let a = &args[i];
                if a == "--json" { json = true; i += 1; }
                else if a == "--size" || a.starts_with("--size=") {
                    let v = if a == "--size" { i += 1; args.get(i).cloned() } else { Some(a[7..].to_string()) };
                    match v.as_deref().and_then(parse_part_size) {
                        Some(n) if size.is_none() => size = Some(n),
                        _ => { eprintln!("flarium-archive: split needs one valid --size like 700MB"); code = 2; break; }
                    }
                    i += 1;
                } else if a == "--out" || a.starts_with("--out=") {
                    let v = if a == "--out" { i += 1; args.get(i).cloned() } else { Some(a[6..].to_string()) };
                    match v { Some(d) if out_dir.is_none() && !d.is_empty() => out_dir = Some(d),
                        _ => { eprintln!("flarium-archive: split --out needs one folder"); code = 2; break; } }
                    i += 1;
                } else if a.starts_with("--") { eprintln!("flarium-archive: unknown option: {a}"); code = 2; break; }
                else if archive.is_none() { archive = Some(a.clone()); i += 1; }
                else { eprintln!("flarium-archive: split takes one archive"); code = 2; break; }
            }
            if code != 0 { code } else {
                match (archive, size) {
                    (Some(archive), Some(size)) => match split_archive(&archive, size, out_dir.as_deref()) {
                        Ok((card, parts, total, sha)) => {
                            if json {
                                let mut s = format!("{{\"archive\":{},\"archive_sha256\":{},\"size\":{},\"part_size\":{},\"card\":{},\"parts\":[",
                                    json_escape(&archive), json_escape(&sha), total, size, json_escape(&card));
                                for (i, p) in parts.iter().enumerate() {
                                    if i > 0 { s.push(','); }
                                    s.push_str(&format!("{{\"name\":{},\"size\":{},\"sha256\":{}}}",
                                        json_escape(&p.name), p.size, json_escape(&p.sha)));
                                }
                                s.push_str("]}"); println!("{s}");
                            } else {
                                for p in &parts { println!("{} ({} bytes)", p.name, p.size); }
                                println!("split {archive} into {} part{}; rejoin card: {card} (original kept)",
                                    parts.len(), if parts.len() == 1 { "" } else { "s" });
                            }
                            0
                        }
                        Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
                    },
                    _ => { eprintln!("flarium-archive: split needs an archive and --size like 700MB"); 2 }
                }
            }
        },
        Some("join") => {
            let mut out: Option<String> = None;
            let mut json = false;
            let mut card: Option<String> = None;
            let mut code = 0;
            let mut i = 1;
            while i < args.len() {
                let a = &args[i];
                if a == "--json" { json = true; i += 1; }
                else if a == "--out" || a.starts_with("--out=") {
                    let v = if a == "--out" { i += 1; args.get(i).cloned() } else { Some(a[6..].to_string()) };
                    match v { Some(d) if out.is_none() && !d.is_empty() => out = Some(d),
                        _ => { eprintln!("flarium-archive: join --out needs one path"); code = 2; break; } }
                    i += 1;
                } else if a.starts_with("--") { eprintln!("flarium-archive: unknown option: {a}"); code = 2; break; }
                else if card.is_none() { card = Some(a.clone()); i += 1; }
                else { eprintln!("flarium-archive: join takes one card"); code = 2; break; }
            }
            if code != 0 { code } else {
                match card {
                    Some(card) => match join_parts(&card, out.as_deref()) {
                        Ok((path, bytes)) => {
                            if json { println!("{{\"joined\":{},\"size\":{}}}", json_escape(&path), bytes); }
                            else { println!("joined {card} -> {path} ({bytes} bytes, hash checked)"); }
                            0
                        }
                        Err((code, e)) => { eprintln!("flarium-archive: {e}"); code }
                    },
                    None => { eprintln!("flarium-archive: join needs a split card"); 2 }
                }
            }
        },
        Some("extract") => match args.get(1) {
            Some(path) => {
                let mut only: Option<String> = None;
                let mut dest: Option<String> = None;
                let mut i = 2;
                let mut code = 0;
                while i < args.len() {
                    if args[i] == "--only" {
                        if only.is_some() { eprintln!("flarium-archive: --only given twice"); code = 2; break; }
                        let Some(v) = args.get(i + 1) else {
                            eprintln!("flarium-archive: --only needs an entry name"); code = 2; break;
                        };
                        only = Some(v.clone());
                        i += 2;
                    } else if let Some(rest) = args[i].strip_prefix("--only=") {
                        if only.is_some() { eprintln!("flarium-archive: --only given twice"); code = 2; break; }
                        if rest.is_empty() { eprintln!("flarium-archive: --only needs an entry name"); code = 2; break; }
                        only = Some(rest.to_string());
                        i += 1;
                    } else if args[i].starts_with("--") {
                        eprintln!("flarium-archive: unknown option: {}", args[i]); code = 2; break;
                    } else if dest.is_none() {
                        dest = Some(args[i].clone());
                        i += 1;
                    } else {
                        eprintln!("flarium-archive: extract takes one destination"); code = 2; break;
                    }
                }
                if code != 0 { code } else {
                    let dest = dest.unwrap_or_else(|| ".".into());
                    match only {
                        Some(entry) => match extract_only(path, &entry, &dest) {
                            Ok(target) => { println!("extracted {entry} from {path} -> {target}"); 0 }
                            Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
                        },
                        None => match extract(path, &dest) {
                            Ok(()) => { println!("extracted {path} -> {dest}"); 0 }
                            Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
                        },
                    }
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
        Some("add") => match args.get(1) {
            Some(archive) => {
                let mut replace = false;
                let mut paths: Vec<String> = Vec::new();
                let mut literal = false;
                for a in &args[2..] {
                    if literal { paths.push(a.clone()); }
                    else if a == "--" { literal = true; }
                    else if a == "--replace" { replace = true; }
                    else if a.starts_with("--") {
                        eprintln!("flarium-archive: unknown option: {a}");
                        exit(2);
                    } else { paths.push(a.clone()); }
                }
                match add_to_archive(archive, &paths, replace) {
                    Ok(()) => { println!("added to {archive}"); 0 }
                    Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
                }
            }
            None => { eprintln!("flarium-archive: add needs an archive and inputs"); 2 }
        },
        Some("remove") => match args.get(1) {
            Some(archive) => {
                let mut allow_empty = false;
                let mut json = false;
                let mut entries: Vec<String> = Vec::new();
                let mut literal = false;
                for a in &args[2..] {
                    if literal { entries.push(a.clone()); }
                    else if a == "--" { literal = true; }
                    else if a == "--json" { json = true; }
                    else if a == "--allow-empty" { allow_empty = true; }
                    else if a.starts_with("--") {
                        eprintln!("flarium-archive: unknown option: {a}");
                        exit(2);
                    } else { entries.push(a.clone()); }
                }
                if entries.is_empty() {
                    eprintln!("flarium-archive: remove needs an archive and at least one entry");
                    2
                } else {
                    match remove_from_archive(archive, &entries, allow_empty) {
                        Ok(outcome) => {
                            if json {
                                let mut s = format!("{{\"archive\":{},\"removed\":[", json_escape(archive));
                                for (i, e) in outcome.removed.iter().enumerate() {
                                    if i > 0 { s.push(','); }
                                    s.push_str(&json_escape(e));
                                }
                                s.push_str(&format!("],\"remaining\":{}}}", outcome.remaining));
                                println!("{s}");
                            } else {
                                for e in &outcome.removed { println!("removed {e}"); }
                                println!("removed {} entr{} from {} ({} remaining)",
                                    outcome.removed.len(),
                                    if outcome.removed.len() == 1 { "y" } else { "ies" },
                                    archive, outcome.remaining);
                            }
                            0
                        }
                        Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
                    }
                }
            }
            None => { eprintln!("flarium-archive: remove needs an archive and at least one entry"); 2 }
        },
        Some("rename") => match args.get(1) {
            Some(archive) => {
                let mut json = false;
                let mut names: Vec<String> = Vec::new();
                let mut literal = false;
                for a in &args[2..] {
                    if literal { names.push(a.clone()); }
                    else if a == "--" { literal = true; }
                    else if a == "--json" { json = true; }
                    else if a.starts_with("--") {
                        eprintln!("flarium-archive: unknown option: {a}");
                        exit(2);
                    } else { names.push(a.clone()); }
                }
                if names.len() != 2 {
                    eprintln!("flarium-archive: rename needs an archive, an entry and a new name");
                    2
                } else {
                    match rename_in_archive(archive, &names[0], &names[1]) {
                        Ok(outcome) => {
                            if json {
                                println!("{{\"archive\":{},\"from\":{},\"to\":{}}}",
                                    json_escape(archive), json_escape(&outcome.from),
                                    json_escape(&outcome.to));
                            } else {
                                println!("renamed {} -> {} in {}", outcome.from, outcome.to, archive);
                            }
                            0
                        }
                        Err(e) => { eprintln!("flarium-archive: {e}"); 1 }
                    }
                }
            }
            None => { eprintln!("flarium-archive: rename needs an archive, an entry and a new name"); 2 }
        },
        Some(other) => { eprintln!("flarium-archive: unknown command: {other}"); usage(); 2 }
    };
    if code != 0 { std::process::exit(code); }
}

fn exit(code: i32) -> ! { std::process::exit(code) }
