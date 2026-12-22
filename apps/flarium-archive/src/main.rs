//! flarium-archive -- Flair Archive, list/extract/create/add archives.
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

struct PeekEntry { name: String, size: Option<u64> }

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
                if let Some(name) = it.next() { out.push(PeekEntry { name: name.trim().to_string(), size: Some(size) }); }
            }
        }
        "tar" => {
            // tar -tvf rows: "<mode> <owner> <size> <date> <time> <name>[ -> target]"
            for line in output_of("tar", &["-tvf", archive])?.lines() {
                let fields: Vec<&str> = line.split_whitespace().collect();
                if fields.len() < 6 { continue; }
                let Ok(size) = fields[2].parse::<u64>() else { continue };
                // Name starts after the 5th field; keep any spaces in it.
                let mut idx = 0; let mut seen = 0;
                for (i, c) in line.char_indices() {
                    if c.is_whitespace() && !line[..i].ends_with(char::is_whitespace) { seen += 1; if seen == 5 { idx = i; break; } }
                }
                if idx == 0 { continue; }
                let name = line[idx..].trim().split(" -> ").next().unwrap_or("").to_string();
                if !name.is_empty() { out.push(PeekEntry { name, size: Some(size) }); }
            }
        }
        "7z" => {
            let raw = output_of("7z", &["l", "-slt", archive]).or_else(|_| output_of("7zz", &["l", "-slt", archive]))?;
            let (mut name, mut size) = (None::<String>, None::<u64>);
            for line in raw.lines().chain([""]) {
                if let Some(v) = line.strip_prefix("Path = ") {
                    if let Some(n) = name.take() {
                        if n != archive && n != archive.trim_start_matches("./") { out.push(PeekEntry { name: n, size }); }
                    }
                    name = Some(v.trim().to_string()); size = None;
                } else if let Some(v) = line.strip_prefix("Size = ") {
                    size = v.trim().parse::<u64>().ok();
                }
            }
            if let Some(n) = name {
                if n != archive && n != archive.trim_start_matches("./") { out.push(PeekEntry { name: n, size }); }
            }
        }
        _ => return Err("unsupported".into()),
    }
    Ok(out)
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
       flarium-archive peek <archive> [--json]\n\
       flarium-archive find <archive> <text...> [--json]\n\
       flarium-archive extract <archive> [dest]\n\
       flarium-archive extract <archive> --only <entry> [dest]\n\
       flarium-archive create <out.zip|out.tar.gz|out.7z> <paths...>\n\
       flarium-archive add <archive> <paths...> [--replace]\n\
       flarium-archive remove <archive> <entry...> [--allow-empty] [--json]\n\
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
        Some(other) => { eprintln!("flarium-archive: unknown command: {other}"); usage(); 2 }
    };
    if code != 0 { std::process::exit(code); }
}

fn exit(code: i32) -> ! { std::process::exit(code) }
