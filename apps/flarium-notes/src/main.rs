//! flarium-notes -- Flair Notes, the FlairiumOS notebook.
//! Std-only Rust backend: notes store + CLI + QML window via plasmawindowed.
use std::env;
use std::fs;
use std::path::PathBuf;
use std::process::Command;
use std::time::{SystemTime, UNIX_EPOCH};

const VERSION: &str = "0.2.0";
const APP: &str = "flarium-notes";
const PLUGIN: &str = "org.flarium.notes";

#[derive(Clone)]
struct Note {
    id: String,
    title: String,
    body: String,
    modified: u64,
    pinned: bool,
}

struct OpenFile {
    path: String,
    name: String,
    body: String,
}

fn read_open_file(raw: &str) -> Result<OpenFile, String> {
    let path = PathBuf::from(raw);
    if !path.is_file() {
        return Err(format!("file not found: {raw}"));
    }
    let body = fs::read_to_string(&path).map_err(|e| format!("cannot read {raw}: {e}"))?;
    let name = path.file_name().and_then(|s| s.to_str()).unwrap_or("file").to_string();
    Ok(OpenFile { path: raw.to_string(), name, body })
}

fn notes_dir() -> PathBuf {
    if let Ok(d) = env::var("FLARIUM_NOTES_DIR") {
        return PathBuf::from(d);
    }
    let home = env::var("HOME").unwrap_or_else(|_| "/tmp".into());
    PathBuf::from(home).join(".local/share/flarium/notes")
}

fn json_escape(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 2);
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn json_field(raw: &str, key: &str) -> Option<String> {
    let needle = format!("\"{}\"", key);
    let mut rest = raw.find(&needle)? + needle.len();
    let bytes = raw.as_bytes();
    while rest < bytes.len() && (bytes[rest] == b' ' || bytes[rest] == b':' || bytes[rest] == b'\t') {
        rest += 1;
    }
    if rest >= bytes.len() || bytes[rest] != b'"' {
        return None;
    }
    rest += 1;
    let mut out = String::new();
    let mut chars = raw[rest..].chars();
    while let Some(c) = chars.next() {
        match c {
            '"' => return Some(out),
            '\\' => match chars.next()? {
                'n' => out.push('\n'),
                'r' => out.push('\r'),
                't' => out.push('\t'),
                '"' => out.push('"'),
                '\\' => out.push('\\'),
                '/' => out.push('/'),
                'u' => {
                    let hex: String = chars.by_ref().take(4).collect();
                    if let Ok(v) = u32::from_str_radix(&hex, 16) {
                        if let Some(ch) = char::from_u32(v) {
                            out.push(ch);
                        }
                    }
                }
                other => out.push(other),
            },
            c => out.push(c),
        }
    }
    Some(out)
}

fn slug(title: &str) -> String {
    let mut s = String::new();
    for c in title.chars() {
        if c.is_ascii_alphanumeric() {
            s.push(c.to_ascii_lowercase());
        } else if !s.ends_with('-') {
            s.push('-');
        }
    }
    let s = s.trim_matches('-').to_string();
    if s.is_empty() { "note".into() } else { s.chars().take(40).collect() }
}

fn trash_dir() -> PathBuf {
    notes_dir().join(".trash")
}

fn pins_path() -> PathBuf {
    notes_dir().join(".pinned")
}

/// Pinned note ids, one per line in `.pinned` beside the notes.
/// Blank, duplicate, or path-like lines are ignored, never trusted.
fn load_pins() -> Vec<String> {
    let Ok(text) = fs::read_to_string(pins_path()) else { return Vec::new(); };
    let mut pins: Vec<String> = Vec::new();
    for line in text.lines() {
        let id = line.trim();
        if id.is_empty() || id.contains('/') || id.contains('\\') || pins.iter().any(|p| p == id) {
            continue;
        }
        pins.push(id.to_string());
    }
    pins
}

fn write_pins(pins: &[String]) -> Result<(), String> {
    let dir = notes_dir();
    fs::create_dir_all(&dir).map_err(|e| format!("cannot open notes dir: {e}"))?;
    let mut text = pins.join("\n");
    if !text.is_empty() { text.push('\n'); }
    fs::write(pins_path(), text).map_err(|e| format!("cannot save pins: {e}"))
}

/// Pin or unpin a live note. Returns (id, pinned now, changed).
/// Pinning twice and unpinning an unpinned note are honest no-ops.
fn set_pinned(key: &str, want: bool) -> Result<(String, bool, bool), String> {
    let note = find_note(&load_notes(), key)
        .ok_or_else(|| format!("note not found: {key}"))?;
    let mut pins = load_pins();
    let has = pins.iter().any(|p| p == &note.id);
    if has == want {
        return Ok((note.id, want, false));
    }
    if want {
        pins.push(note.id.clone());
    } else {
        pins.retain(|p| p != &note.id);
    }
    write_pins(&pins)?;
    Ok((note.id, want, true))
}

fn load_notes() -> Vec<Note> {
    let pins = load_pins();
    let mut notes = load_notes_from(&notes_dir());
    for n in &mut notes {
        n.pinned = pins.iter().any(|p| p == &n.id);
    }
    // Pinned first; newest-first order is kept inside each group.
    notes.sort_by(|a, b| b.pinned.cmp(&a.pinned)
        .then(b.modified.cmp(&a.modified)).then(a.id.cmp(&b.id)));
    notes
}

fn load_trash() -> Vec<Note> {
    load_notes_from(&trash_dir())
}

fn load_notes_from(dir: &PathBuf) -> Vec<Note> {
    let mut notes = Vec::new();
    let Ok(rd) = fs::read_dir(&dir) else { return notes; };
    for entry in rd.flatten() {
        let path = entry.path();
        if path.extension().and_then(|e| e.to_str()) != Some("note") { continue; }
        let Ok(text) = fs::read_to_string(&path) else { continue; };
        let mut lines = text.splitn(2, '\n');
        let title = lines.next().unwrap_or("Untitled").trim().to_string();
        let body = lines.next().unwrap_or("").to_string();
        let id = path.file_stem().and_then(|s| s.to_str()).unwrap_or("").to_string();
        let modified = entry.metadata().and_then(|m| m.modified()).ok()
            .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
            .map(|d| d.as_secs()).unwrap_or(0);
        notes.push(Note { id, title, body, modified, pinned: false });
    }
    notes.sort_by(|a, b| b.modified.cmp(&a.modified).then(a.id.cmp(&b.id)));
    notes
}

fn write_note(id: &str, title: &str, body: &str) -> std::io::Result<PathBuf> {
    let dir = notes_dir();
    fs::create_dir_all(&dir)?;
    let path = dir.join(format!("{}.note", id));
    let title = if title.trim().is_empty() { "Untitled" } else { title.trim() };
    fs::write(&path, format!("{}\n{}", title, body))?;
    Ok(path)
}

fn new_id(title: &str) -> String {
    let secs = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    let dir = notes_dir();
    let mut id = format!("{}-{}", slug(title), secs);
    let mut n = 2;
    while dir.join(format!("{}.note", id)).exists() {
        id = format!("{}-{}-{}", slug(title), secs, n);
        n += 1;
    }
    id
}

/// Move a live note into .trash instead of erasing it: delete is undoable.
/// Returns the id it has in the trash (suffixed if that name was taken).
fn trash_note(key: &str) -> Result<String, String> {
    let note = find_note(&load_notes(), key)
        .ok_or_else(|| format!("note not found: {key}"))?;
    let from = notes_dir().join(format!("{}.note", note.id));
    let dir = trash_dir();
    fs::create_dir_all(&dir).map_err(|e| format!("cannot create trash: {e}"))?;
    let mut id = note.id.clone();
    let mut n = 2;
    while dir.join(format!("{id}.note")).exists() {
        id = format!("{}-{n}", note.id);
        n += 1;
    }
    fs::rename(&from, dir.join(format!("{id}.note")))
        .map_err(|e| format!("cannot trash {}: {e}", note.id))?;
    // A trashed note loses its pin, so restoring it later does not
    // silently resurrect a pin the owner may have forgotten.
    let pins = load_pins();
    if pins.iter().any(|p| p == &note.id) {
        let kept: Vec<String> = pins.into_iter().filter(|p| p != &note.id).collect();
        let _ = write_pins(&kept);
    }
    Ok(id)
}

/// Bring a trashed note back. If a live note already uses its id, the
/// restored copy gets a fresh suffixed id rather than overwriting it.
fn restore_note(key: &str) -> Result<String, String> {
    let note = find_note(&load_trash(), key)
        .ok_or_else(|| format!("note not in trash: {key}"))?;
    let from = trash_dir().join(format!("{}.note", note.id));
    let dir = notes_dir();
    fs::create_dir_all(&dir).map_err(|e| format!("cannot open notes dir: {e}"))?;
    let mut id = note.id.clone();
    let mut n = 2;
    while dir.join(format!("{id}.note")).exists() {
        id = format!("{}-restored-{n}", note.id);
        n += 1;
    }
    fs::rename(&from, dir.join(format!("{id}.note")))
        .map_err(|e| format!("cannot restore {}: {e}", note.id))?;
    Ok(id)
}

/// One regular `*.note` file in the trash directory, read the same way
/// `load_trash()` reads it, plus the size and mtime emptying needs.
#[derive(Clone)]
struct TrashItem {
    id: String,
    title: String,
    path: PathBuf,
    bytes: u64,
    mtime: u64,
}

struct EmptyReport {
    dry_run: bool,
    selected: Vec<TrashItem>,
    removed: Vec<TrashItem>,
    kept: usize,
    bytes: u64,
    failed: Vec<String>,
    pin_error: Option<String>,
}

/// Read the trash without following symlinks: only regular `*.note` files
/// inside `.trash` count. A symlinked `.trash` itself is refused.
fn scan_trash_for_empty() -> Result<Vec<TrashItem>, String> {
    let dir = trash_dir();
    let meta = match fs::symlink_metadata(&dir) {
        Ok(m) => m,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(Vec::new()),
        Err(e) => return Err(format!("cannot inspect trash: {e}")),
    };
    if meta.file_type().is_symlink() {
        return Err(format!("refusing to empty trash: {} is a symlink", dir.display()));
    }
    if !meta.is_dir() {
        return Err(format!("trash is not a directory: {}", dir.display()));
    }
    let rd = fs::read_dir(&dir).map_err(|e| format!("cannot read trash: {e}"))?;
    let mut items = Vec::new();
    for entry in rd {
        let entry = entry.map_err(|e| format!("cannot read trash: {e}"))?;
        let path = entry.path();
        if path.extension().and_then(|e| e.to_str()) != Some("note") { continue; }
        let ft = entry.file_type().map_err(|e| format!("cannot inspect {}: {e}", path.display()))?;
        // Symlinks and other non-regular entries are skipped, never followed.
        if !ft.is_file() { continue; }
        let meta = entry.metadata().map_err(|e| format!("cannot inspect {}: {e}", path.display()))?;
        let Ok(text) = fs::read_to_string(&path) else { continue; };
        let title = text.splitn(2, '\n').next().unwrap_or("Untitled").trim().to_string();
        let id = path.file_stem().and_then(|s| s.to_str()).unwrap_or("").to_string();
        let mtime = meta.modified().ok()
            .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
            .map(|d| d.as_secs()).unwrap_or(0);
        items.push(TrashItem { id, title, path, bytes: meta.len(), mtime });
    }
    items.sort_by(|a, b| a.mtime.cmp(&b.mtime).then(a.id.cmp(&b.id)));
    Ok(items)
}

/// Empty the trash, or preview it when `dry_run` is true. `older_than_days`
/// limits removal to files at least that many whole days old. Nothing is
/// removed on a bad value (the caller validates first). A file that cannot
/// be removed is recorded in `failed` and the rest still go. Pins for removed
/// notes are dropped from `.pinned`. This is the single code path used by
/// the CLI and the window action.
fn empty_trash(older_than_days: Option<u64>, dry_run: bool, json: bool) -> Result<EmptyReport, String> {
    let all = scan_trash_for_empty()?;
    let now = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    let limit = older_than_days.map(|d| d.saturating_mul(86_400));
    let selected: Vec<TrashItem> = all.iter().filter(|it| match limit {
        None => true,
        Some(secs) => now.saturating_sub(it.mtime) >= secs,
    }).cloned().collect();
    let mut report = EmptyReport {
        dry_run,
        selected: selected.clone(),
        removed: Vec::new(),
        kept: all.len(),
        bytes: 0,
        failed: Vec::new(),
        pin_error: None,
    };
    if dry_run {
        return Ok(report);
    }
    // Print a line before deleting. In JSON mode it goes to stderr so stdout
    // stays machine-readable.
    if json {
        eprintln!("flarium-notes: emptying trash: removing {} note(s)", selected.len());
    } else {
        println!("emptying trash: removing {} note(s)", selected.len());
    }
    for item in &selected {
        match fs::remove_file(&item.path) {
            Ok(()) => {
                report.bytes += item.bytes;
                report.removed.push(item.clone());
            }
            Err(e) => report.failed.push(format!("{}: {e}", item.path.display())),
        }
    }
    report.kept = all.len().saturating_sub(report.removed.len());
    if !report.removed.is_empty() {
        let pins = load_pins();
        let kept_pins: Vec<String> = pins.iter()
            .filter(|p| !report.removed.iter().any(|r| &r.id == *p))
            .cloned().collect();
        if kept_pins.len() != pins.len() {
            if let Err(e) = write_pins(&kept_pins) {
                report.pin_error = Some(e);
            }
        }
    }
    Ok(report)
}

fn parse_whole_days(raw: &str) -> Option<u64> {
    if raw.is_empty() || !raw.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    raw.parse::<u64>().ok()
}

fn print_empty_report(report: &EmptyReport, json: bool) -> i32 {
    if json {
        let mut s = String::from("{");
        s.push_str(&format!("\"dry_run\":{},", report.dry_run));
        s.push_str(&format!("\"removed\":{},", report.removed.len()));
        s.push_str(&format!("\"kept\":{},", report.kept));
        s.push_str(&format!("\"bytes\":{},", report.bytes));
        s.push_str("\"removed_notes\":[");
        for (i, n) in report.removed.iter().enumerate() {
            if i > 0 { s.push(','); }
            s.push_str(&format!("{{\"id\":{},\"title\":{}}}", json_escape(&n.id), json_escape(&n.title)));
        }
        s.push_str("],\"would_remove\":[");
        if report.dry_run {
            for (i, n) in report.selected.iter().enumerate() {
                if i > 0 { s.push(','); }
                s.push_str(&format!("{{\"id\":{},\"title\":{},\"bytes\":{}}}", json_escape(&n.id), json_escape(&n.title), n.bytes));
            }
        }
        s.push_str("],\"failed\":[");
        for (i, msg) in report.failed.iter().enumerate() {
            if i > 0 { s.push(','); }
            s.push_str(&json_escape(msg));
        }
        s.push_str("]}");
        println!("{s}");
    } else if report.dry_run {
        println!("dry run: would remove {} note(s), nothing was removed", report.selected.len());
        for n in &report.selected {
            println!("would remove {}\t{}", n.id, n.title);
        }
    } else {
        for n in &report.removed {
            println!("removed {}\t{}", n.id, n.title);
        }
        println!("removed {} note(s), kept {} note(s), freed {} bytes",
            report.removed.len(), report.kept, report.bytes);
    }
    for msg in &report.failed {
        eprintln!("flarium-notes: cannot remove {msg}");
    }
    let mut code = if report.failed.is_empty() { 0 } else { 1 };
    if let Some(e) = &report.pin_error {
        eprintln!("flarium-notes: {e}");
        code = 1;
    }
    code
}

/// Copy a live note as a fresh starting point (template use): same body,
/// new id, original untouched. The pin is deliberately not copied -- a
/// duplicate has not earned the top of the list yet. Without an explicit
/// title the copy is "<title> copy", then "<title> copy 2", and so on, so
/// duplicating twice never makes two notes with the same title. Trashed
/// notes cannot be duplicated; restore first, so trash stays trash.
/// Returns (new id, new title).
fn duplicate_note(key: &str, title: Option<&str>) -> Result<(String, String), String> {
    let notes = load_notes();
    let note = find_note(&notes, key)
        .ok_or_else(|| format!("note not found: {key}"))?;
    let title = match title.map(str::trim).filter(|t| !t.is_empty()) {
        Some(t) => t.to_string(),
        None => {
            let taken = |t: &str| notes.iter().any(|n| n.title.eq_ignore_ascii_case(t));
            let mut candidate = format!("{} copy", note.title);
            let mut n = 2;
            while taken(&candidate) {
                candidate = format!("{} copy {n}", note.title);
                n += 1;
            }
            candidate
        }
    };
    let id = new_id(&title);
    write_note(&id, &title, &note.body)
        .map_err(|e| format!("cannot duplicate {}: {e}", note.id))?;
    Ok((id, title))
}


/// The export folder is created when missing. A path that exists but is
/// not a directory is refused by name instead of failing obscurely.
fn prepare_export_dir(out_dir: Option<&str>) -> Result<PathBuf, String> {
    let dir = PathBuf::from(out_dir.unwrap_or("."));
    match fs::metadata(&dir) {
        Ok(m) if m.is_dir() => return Ok(dir),
        Ok(_) => return Err(format!("export output path is not a directory: {}", dir.display())),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
        Err(e) => return Err(format!("cannot inspect export dir {}: {e}", dir.display())),
    }
    fs::create_dir_all(&dir)
        .map_err(|e| format!("cannot create export dir {}: {e}", dir.display()))?;
    Ok(dir)
}

fn export_text(note: &Note) -> String {
    let mut text = format!("# {}\n\n{}", note.title, note.body);
    if !text.ends_with('\n') { text.push('\n'); }
    text
}

/// Write one export file the way every export does: the filename is the
/// title slug; an existing file is never overwritten -- a "-2", "-3", ...
/// suffix is taken instead (create_new reserves the name, so even a race
/// cannot clobber). The bytes first go to a temp file in the same folder
/// and are renamed into place, so a failed write leaves no half-written
/// file behind.
fn write_export_file(dir: &PathBuf, note: &Note, text: &str) -> Result<PathBuf, String> {
    use std::io::Write;
    let mut base = slug(&note.title);
    if base.trim().is_empty() { base = "untitled".into(); }
    let mut n = 1;
    loop {
        let name = if n == 1 { format!("{base}.md") } else { format!("{base}-{n}.md") };
        let path = dir.join(&name);
        match fs::OpenOptions::new().write(true).create_new(true).open(&path) {
            Ok(f) => drop(f),
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => { n += 1; continue; }
            Err(e) => return Err(format!("cannot export {} ({}): {e}", note.id, note.title)),
        }
        let mut tmp_path = None;
        let mut tmp_file = None;
        let mut t = 0u32;
        loop {
            let cand = dir.join(format!(".{name}.{}.{}.tmp", std::process::id(), t));
            match fs::OpenOptions::new().write(true).create_new(true).open(&cand) {
                Ok(f) => { tmp_path = Some(cand); tmp_file = Some(f); break; }
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists && t < 1000 => { t += 1; }
                Err(e) => {
                    let _ = fs::remove_file(&path);
                    return Err(format!("cannot export {} ({}): {e}", note.id, note.title));
                }
            }
        }
        let tmp_path = tmp_path.unwrap();
        let mut f = tmp_file.unwrap();
        let written = f.write_all(text.as_bytes()).and_then(|_| f.sync_all());
        drop(f);
        if let Err(e) = written {
            let _ = fs::remove_file(&tmp_path);
            let _ = fs::remove_file(&path);
            return Err(format!("cannot export {} ({}): {e}", note.id, note.title));
        }
        if let Err(e) = fs::rename(&tmp_path, &path) {
            let _ = fs::remove_file(&tmp_path);
            let _ = fs::remove_file(&path);
            return Err(format!("cannot export {} ({}): {e}", note.id, note.title));
        }
        return Ok(path);
    }
}

/// Export one live note as a plain Markdown file: "# <title>" then the
/// body, so it reads anywhere without FlairiumOS. Trashed notes cannot
/// be exported; restore first, so trash stays trash. Returns the path
/// written.
fn export_note(key: &str, out_dir: Option<&str>) -> Result<PathBuf, String> {
    let note = find_note(&load_notes(), key)
        .ok_or_else(|| format!("note not found: {key}"))?;
    let dir = prepare_export_dir(out_dir)?;
    let text = export_text(&note);
    write_export_file(&dir, &note, &text)
}

struct ExportItem {
    id: String,
    title: String,
    path: String,
}

struct ExportAllReport {
    exported: Vec<ExportItem>,
    skipped_trash: usize,
    bytes: u64,
    failed: Vec<String>,
}

/// Back up every live note at once: one plain Markdown file per note,
/// written with the same naming, overwrite and format rules as the
/// single export. Trashed notes stay out and are counted. A note that
/// cannot be written is named and the rest still go.
fn export_all(out_dir: Option<&str>) -> Result<ExportAllReport, String> {
    let dir = prepare_export_dir(out_dir)?;
    let notes = load_notes();
    let skipped_trash = load_trash().len();
    let mut report = ExportAllReport {
        exported: Vec::new(),
        skipped_trash,
        bytes: 0,
        failed: Vec::new(),
    };
    for note in &notes {
        let text = export_text(note);
        match write_export_file(&dir, note, &text) {
            Ok(path) => {
                report.bytes += text.len() as u64;
                report.exported.push(ExportItem {
                    id: note.id.clone(),
                    title: note.title.clone(),
                    path: path.display().to_string(),
                });
            }
            Err(e) => report.failed.push(e),
        }
    }
    Ok(report)
}

fn print_export_all(report: &ExportAllReport, json: bool) -> i32 {
    if json {
        let mut s = String::from("{");
        s.push_str(&format!("\"exported\":{},", report.exported.len()));
        s.push_str(&format!("\"skippedTrash\":{},", report.skipped_trash));
        s.push_str(&format!("\"bytes\":{},", report.bytes));
        s.push_str("\"notes\":[");
        for (i, n) in report.exported.iter().enumerate() {
            if i > 0 { s.push(','); }
            s.push_str(&format!("{{\"id\":{},\"title\":{},\"path\":{}}}",
                json_escape(&n.id), json_escape(&n.title), json_escape(&n.path)));
        }
        s.push_str("],\"failed\":[");
        for (i, msg) in report.failed.iter().enumerate() {
            if i > 0 { s.push(','); }
            s.push_str(&json_escape(msg));
        }
        s.push_str("]}");
        println!("{s}");
    } else {
        for n in &report.exported {
            println!("exported {}", n.path);
        }
        if report.exported.is_empty() && report.skipped_trash == 0 {
            println!("exported 0 notes");
        } else {
            println!("exported {} notes, skipped {} trashed note(s)",
                report.exported.len(), report.skipped_trash);
        }
    }
    for msg in &report.failed {
        eprintln!("flarium-notes: {msg}");
    }
    if report.failed.is_empty() { 0 } else { 1 }
}

/// Import one plain Markdown/text file as a fresh note: export's other
/// half, so a note that left FlairiumOS can come back. A leading
/// "# <title>" heading (exactly what `export` writes) becomes the title
/// and the rest is the body; without one the filename stem is the title
/// and the whole file is the body. An explicit title overrides both.
/// The source file is never touched, an existing note is never
/// overwritten (fresh id; a taken title gets " 2", " 3", ...), and
/// anything that is not a small plain-text .md/.markdown/.txt file is
/// refused by name rather than guessed at. Returns (new id, title).
fn import_note(raw: &str, title: Option<&str>) -> Result<(String, String), String> {
    const MAX_BYTES: u64 = 2 * 1024 * 1024;
    let path = PathBuf::from(raw);
    let meta = fs::symlink_metadata(&path)
        .map_err(|_| format!("file not found: {raw}"))?;
    if meta.file_type().is_symlink() {
        return Err(format!("refusing to import a symlink: {raw}"));
    }
    if !meta.is_file() {
        return Err(format!("not a file: {raw}"));
    }
    let ext = path.extension().and_then(|e| e.to_str())
        .unwrap_or("").to_ascii_lowercase();
    if !matches!(ext.as_str(), "md" | "markdown" | "txt") {
        return Err(format!(
            "refusing to import {raw}: only .md, .markdown or .txt plain-text files"));
    }
    if meta.len() > MAX_BYTES {
        return Err(format!(
            "refusing to import {raw}: {} bytes is over the 2 MiB note limit", meta.len()));
    }
    let text = fs::read_to_string(&path)
        .map_err(|e| format!("cannot import {raw} as plain text: {e}"))?;
    let text = text.strip_prefix('\u{feff}').unwrap_or(&text).replace("\r\n", "\n");
    if text.trim().is_empty() {
        return Err(format!("refusing to import {raw}: the file is empty"));
    }
    let (heading, body) = match text.split_once('\n') {
        Some((first, rest)) if first.starts_with("# ") && !first[2..].trim().is_empty() => {
            (Some(first[2..].trim().to_string()),
             rest.strip_prefix('\n').unwrap_or(rest).to_string())
        }
        _ if text.starts_with("# ") && !text[2..].trim().is_empty() => {
            (Some(text[2..].trim().to_string()), String::new())
        }
        _ => (None, text.clone()),
    };
    let stem_title = path.file_stem().and_then(|s| s.to_str()).unwrap_or("note")
        .replace(['-', '_'], " ");
    let wanted = title.map(str::trim).filter(|t| !t.is_empty())
        .map(str::to_string).or(heading)
        .unwrap_or_else(|| if stem_title.trim().is_empty() {
            "Untitled".into()
        } else {
            stem_title.trim().to_string()
        });
    let notes = load_notes();
    let taken = |t: &str| notes.iter().any(|n| n.title.eq_ignore_ascii_case(t));
    let mut title = wanted.clone();
    let mut n = 2;
    while taken(&title) {
        title = format!("{wanted} {n}");
        n += 1;
    }
    let body = body.trim_end_matches('\n').to_string();
    let id = new_id(&title);
    write_note(&id, &title, &body)
        .map_err(|e| format!("cannot import {raw}: {e}"))?;
    Ok((id, title))
}

/// Word/char/line counts plus a reading-time estimate for a note body.
/// Reading time assumes 200 words a minute, rounded up to whole seconds;
/// an empty note honestly reads in 0 seconds, never "<1 min".
fn note_stats(body: &str) -> (usize, usize, usize, usize) {
    let words = body.split_whitespace().count();
    let chars = body.chars().count();
    let lines = if body.is_empty() { 0 } else { body.lines().count() };
    let reading_seconds = (words * 60).div_ceil(200);
    (words, chars, lines, reading_seconds)
}

fn reading_label(words: usize, reading_seconds: usize) -> String {
    if words == 0 {
        "empty".to_string()
    } else if reading_seconds < 60 {
        format!("{words} words, under a minute to read")
    } else {
        let mins = reading_seconds.div_ceil(60);
        format!("{words} words, about {mins} min to read")
    }
}

/// Headings in a note body, for a jump-to outline of a long note.
/// Markdown ATX headings (`#`..`######` + space) only; a `#` with no
/// space, seven-plus hashes, or an empty heading is plain text, not a
/// heading. Lines inside a fenced code block (``` or ~~~) never count,
/// so a shell comment in a pasted script cannot fake a section.
/// Closing hashes (`## Title ##`) are stripped. Returns
/// (level, text, 1-based line number) in document order.
fn note_outline(body: &str) -> Vec<(usize, String, usize)> {
    let mut out = Vec::new();
    let mut fence: Option<char> = None;
    for (i, raw) in body.lines().enumerate() {
        let line = raw.trim_start_matches(' ');
        if raw.len() - line.len() > 3 {
            continue; // indented code block territory, not a heading
        }
        let fence_char = if line.starts_with("```") {
            Some('`')
        } else if line.starts_with("~~~") {
            Some('~')
        } else {
            None
        };
        if let Some(c) = fence_char {
            match fence {
                None => fence = Some(c),
                Some(open) if open == c => fence = None,
                Some(_) => {} // other fence kind inside a block is content
            }
            continue;
        }
        if fence.is_some() {
            continue;
        }
        let level = line.bytes().take_while(|b| *b == b'#').count();
        if level == 0 || level > 6 {
            continue;
        }
        let rest = &line[level..];
        if !rest.starts_with([' ', '\t']) {
            continue;
        }
        let mut text = rest.trim();
        // Strip a closing hash run only when a space sets it apart,
        // so a heading ending in e.g. "C#" keeps its text.
        if text.ends_with('#') {
            let bare = text.trim_end_matches('#');
            if bare.ends_with([' ', '\t']) {
                text = bare.trim_end();
            }
        }
        if !text.is_empty() {
            out.push((level, text.to_string(), i + 1));
        }
    }
    out
}

fn find_note(notes: &[Note], key: &str) -> Option<Note> {
    notes.iter().find(|n| n.id == key)
        .or_else(|| notes.iter().find(|n| n.title.eq_ignore_ascii_case(key)))
        .cloned()
}

fn usage() {
    println!("flarium-notes {VERSION} -- Flair Notes (FlairiumOS notebook)\n\
usage: flarium-notes [--window [file]]\n\
       flarium-notes open <file>\n\
       flarium-notes list\n\
       flarium-notes show <id|title>\n\
       flarium-notes new <title> [body]\n\
       flarium-notes save <id> <title> [body]\n\
       flarium-notes delete <id>   (moves to trash, undoable)\n\
       flarium-notes trash         (list trashed notes)\n\
       flarium-notes trash --empty [--older-than <days>] [--dry-run] [--json]\n\
       flarium-notes restore <id|title>\n\
       flarium-notes pin <id|title>    (pinned notes list first)\n\
       flarium-notes unpin <id|title>\n\
       flarium-notes duplicate <id|title> [new title]  (copy as a template)\n\
       flarium-notes export <id|title> [output-dir]  (plain .md, never overwrites)\n\
       flarium-notes export --all [output-dir] [--json]  (back up every live note)\n\
       flarium-notes import <file.md|.txt> [title]  (bring a plain file back in)\n\
       flarium-notes search <text>\n\
       flarium-notes stats [id|title] [--json]  (words + reading time)\n\
       flarium-notes outline <id|title> [--json]  (headings + line numbers)\n\
       flarium-notes --version\n\
With a file, the window opens that text file; SAVE FILE writes back to it \
and SAVE TO NOTES copies it into the notebook.");
}

fn qml_path() -> Option<PathBuf> {
    if let Ok(p) = env::var(format!("FLARIUM_NOTES_QML")) {
        let p = PathBuf::from(p);
        if p.is_file() { return Some(p); }
    }
    for p in ["/usr/local/share/flarium/flarium-notes.qml", "/usr/share/flarium/flarium-notes.qml"] {
        let p = PathBuf::from(p);
        if p.is_file() { return Some(p); }
    }
    let local = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("qml/main.qml");
    if local.is_file() { Some(local) } else { None }
}

fn data_json(notes: &[Note], file: Option<&OpenFile>) -> String {
    let mut s = String::from("{\"notes\":[");
    for (i, n) in notes.iter().enumerate() {
        if i > 0 { s.push(','); }
        let (words, _, _, reading_seconds) = note_stats(&n.body);
        s.push_str(&format!("{{\"id\":{},\"title\":{},\"body\":{},\"words\":{},\"reading_seconds\":{},\"pinned\":{}}}",
            json_escape(&n.id), json_escape(&n.title), json_escape(&n.body), words, reading_seconds, n.pinned));
    }
    s.push_str("],\"trash\":[");
    for (i, n) in load_trash().iter().enumerate() {
        if i > 0 { s.push(','); }
        s.push_str(&format!("{{\"id\":{},\"title\":{}}}",
            json_escape(&n.id), json_escape(&n.title)));
    }
    s.push_str("],\"file\":");
    match file {
        Some(f) => s.push_str(&format!("{{\"path\":{},\"name\":{},\"body\":{}}}",
            json_escape(&f.path), json_escape(&f.name), json_escape(&f.body))),
        None => s.push_str("null"),
    }
    s.push('}');
    s
}

fn handle_action(raw: &str) -> i32 {
    let action = json_field(raw, "action").unwrap_or_default();
    match action.as_str() {
        "save-file" => {
            let path = json_field(raw, "path").unwrap_or_default();
            let body = json_field(raw, "body").unwrap_or_default();
            if path.is_empty() {
                eprintln!("flarium-notes: save-file needs a path");
                return 2;
            }
            match fs::write(&path, body) {
                Ok(()) => { println!("saved file {path}"); 0 }
                Err(e) => { eprintln!("flarium-notes: cannot write {path}: {e}"); 1 }
            }
        }
        "new" | "save" => {
            let title = json_field(raw, "title").unwrap_or_else(|| "Untitled".into());
            let body = json_field(raw, "body").unwrap_or_default();
            let id = if action == "save" {
                json_field(raw, "id").filter(|s| !s.is_empty())
                    .unwrap_or_else(|| new_id(&title))
            } else {
                new_id(&title)
            };
            match write_note(&id, &title, &body) {
                Ok(path) => { println!("saved {}", path.display()); 0 }
                Err(e) => { eprintln!("flarium-notes: cannot save: {e}"); 1 }
            }
        }
        "delete" => {
            let key = json_field(raw, "id").unwrap_or_default();
            match trash_note(&key) {
                Ok(id) => { println!("trashed {id} (restore with: flarium-notes restore {id})"); 0 }
                Err(e) => { eprintln!("flarium-notes: {e}"); 1 }
            }
        }
        "empty-trash" => {
            match empty_trash(None, false, false) {
                Ok(report) => print_empty_report(&report, false),
                Err(e) => { eprintln!("flarium-notes: {e}"); 1 }
            }
        }
        "refresh" => 0,
        other => { eprintln!("flarium-notes: unknown action: {other}"); 2 }
    }
}

fn open_window(file_arg: Option<String>) -> i32 {
    let open_file = match file_arg {
        Some(raw) => match read_open_file(&raw) {
            Ok(f) => {
                println!("flarium-notes: opened file {} ({} bytes)", f.path, f.body.len());
                Some(f)
            }
            Err(e) => {
                eprintln!("flarium-notes: {e}");
                return 1;
            }
        },
        None => None,
    };
    let Some(src) = qml_path() else {
        eprintln!("flarium-notes: QML window file not found");
        return 1;
    };
    let template = match fs::read_to_string(&src) {
        Ok(t) => t,
        Err(e) => { eprintln!("flarium-notes: cannot read {}: {e}", src.display()); return 1; }
    };
    if !template.contains("@FLARIUM_DATA@") {
        eprintln!("flarium-notes: {} has no @FLARIUM_DATA@", src.display());
        return 1;
    }
    let notes = load_notes();
    let qml = template.replace("@FLARIUM_DATA@", &data_json(&notes, open_file.as_ref()));
    let home = env::var("HOME").unwrap_or_else(|_| "/tmp".into());
    let xdg = env::var("XDG_DATA_HOME").unwrap_or_else(|_| format!("{home}/.local/share"));
    let pkg = PathBuf::from(xdg).join("plasma/plasmoids").join(PLUGIN);
    if let Err(e) = fs::create_dir_all(pkg.join("contents/ui")) {
        eprintln!("flarium-notes: cannot create {}: {e}", pkg.display());
        return 1;
    }
    if let Err(e) = fs::write(pkg.join("contents/ui/main.qml"), qml) {
        eprintln!("flarium-notes: cannot write QML: {e}");
        return 1;
    }
    let meta = format!(
        "{{\n  \"KPlugin\": {{\n    \"Id\": \"{PLUGIN}\",\n    \"Name\": \"Flair Notes\",\n    \"Description\": \"FlairiumOS notebook\",\n    \"Icon\": \"flarium-notes\",\n    \"Authors\": [{{ \"Name\": \"OpenFiddles\" }}],\n    \"Category\": \"Office\",\n    \"Version\": \"{VERSION}\",\n    \"License\": \"MIT\"\n  }},\n  \"KPackageStructure\": \"Plasma/Applet\",\n  \"X-Plasma-API-Minimum-Version\": \"6.0\"\n}}\n");
    if let Err(e) = fs::write(pkg.join("metadata.json"), meta) {
        eprintln!("flarium-notes: cannot write metadata: {e}");
        return 1;
    }
    let out = match Command::new("plasmawindowed").arg(PLUGIN).output() {
        Ok(o) => o,
        Err(e) => {
            eprintln!("flarium-notes: cannot start plasmawindowed: {e}");
            return 1;
        }
    };
    let combined = format!("{}{}",
        String::from_utf8_lossy(&out.stdout), String::from_utf8_lossy(&out.stderr));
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
        None => { open_window(None) }
        Some("--window") | Some("window") => open_window(args.get(1).cloned()),
        Some("open") => {
            let Some(file) = args.get(1) else { eprintln!("flarium-notes: open needs a file"); exit(2); };
            open_window(Some(file.clone()))
        }
        Some("--version") | Some("-V") => { println!("{APP} {VERSION}"); 0 }
        Some("--help") | Some("-h") | Some("help") => { usage(); 0 }
        Some("list") => {
            for n in load_notes() { println!("{}\t{}", n.id, n.title); }
            0
        }
        Some("show") => {
            let Some(key) = args.get(1) else { eprintln!("flarium-notes: show needs a note id or title"); exit(2); };
            let notes = load_notes();
            match find_note(&notes, key) {
                Some(n) => { println!("{}\n\n{}", n.title, n.body); 0 }
                None => { eprintln!("flarium-notes: note not found: {key}"); 1 }
            }
        }
        Some("new") => {
            let Some(title) = args.get(1) else { eprintln!("flarium-notes: new needs a title"); exit(2); };
            let body = args[2..].join(" ");
            let id = new_id(title);
            match write_note(&id, title, &body) {
                Ok(path) => { println!("{}", path.display()); 0 }
                Err(e) => { eprintln!("flarium-notes: cannot create note: {e}"); 1 }
            }
        }
        Some("save") => {
            if args.len() < 3 { eprintln!("flarium-notes: save needs <id> <title> [body]"); exit(2); }
            let id = &args[1];
            let title = &args[2];
            let body = args[3..].join(" ");
            match write_note(id, title, &body) {
                Ok(path) => { println!("{}", path.display()); 0 }
                Err(e) => { eprintln!("flarium-notes: cannot save note: {e}"); 1 }
            }
        }
        Some("delete") => {
            let Some(id) = args.get(1) else { eprintln!("flarium-notes: delete needs an id"); exit(2); };
            match trash_note(id) {
                Ok(id) => { println!("trashed {id} (restore with: flarium-notes restore {id})"); 0 }
                Err(e) => { eprintln!("flarium-notes: {e}"); 1 }
            }
        }
        Some("trash") => {
            let mut empty = false;
            let mut dry_run = false;
            let mut json = false;
            let mut older: Option<u64> = None;
            let mut i = 1;
            let mut bad: Option<String> = None;
            while i < args.len() {
                let a = args[i].as_str();
                match a {
                    "--empty" => empty = true,
                    "--dry-run" => dry_run = true,
                    "--json" => json = true,
                    "--older-than" => {
                        let Some(v) = args.get(i + 1) else {
                            bad = Some("--older-than needs a whole number of days".into());
                            break;
                        };
                        match parse_whole_days(v) {
                            Some(d) => older = Some(d),
                            None => {
                                bad = Some(format!("invalid --older-than value: {v} (need a whole number of days)"));
                                break;
                            }
                        }
                        i += 1;
                    }
                    _ if a.starts_with("--older-than=") => {
                        let v = &a["--older-than=".len()..];
                        match parse_whole_days(v) {
                            Some(d) => older = Some(d),
                            None => {
                                bad = Some(format!("invalid --older-than value: {v} (need a whole number of days)"));
                                break;
                            }
                        }
                    }
                    other => {
                        bad = Some(format!("unknown trash option: {other}"));
                        break;
                    }
                }
                i += 1;
            }
            if let Some(msg) = bad {
                eprintln!("flarium-notes: {msg}");
                exit(2);
            }
            if !empty {
                if dry_run || json || older.is_some() {
                    eprintln!("flarium-notes: --dry-run, --json and --older-than need --empty");
                    exit(2);
                }
                let trashed = load_trash();
                if trashed.is_empty() { println!("trash is empty"); }
                for n in trashed { println!("{}\t{}", n.id, n.title); }
                0
            } else {
                match empty_trash(older, dry_run, json) {
                    Ok(report) => print_empty_report(&report, json),
                    Err(e) => { eprintln!("flarium-notes: {e}"); 1 }
                }
            }
        }
        Some("restore") => {
            let Some(key) = args.get(1) else { eprintln!("flarium-notes: restore needs an id or title"); exit(2); };
            match restore_note(key) {
                Ok(id) => { println!("restored {id}"); 0 }
                Err(e) => { eprintln!("flarium-notes: {e}"); 1 }
            }
        }
        Some("pin") | Some("unpin") => {
            let want = args[0] == "pin";
            let Some(key) = args.get(1) else {
                eprintln!("flarium-notes: {} needs an id or title", args[0]); exit(2);
            };
            match set_pinned(key, want) {
                Ok((id, _, true)) => {
                    println!("{} {id}", if want { "pinned" } else { "unpinned" }); 0
                }
                Ok((id, _, false)) => {
                    println!("{id} is already {}", if want { "pinned" } else { "not pinned" }); 0
                }
                Err(e) => { eprintln!("flarium-notes: {e}"); 1 }
            }
        }
        Some("duplicate") => {
            let Some(key) = args.get(1) else {
                eprintln!("flarium-notes: duplicate needs an id or title"); exit(2);
            };
            let title = if args.len() > 2 { Some(args[2..].join(" ")) } else { None };
            match duplicate_note(key, title.as_deref()) {
                Ok((id, title)) => { println!("duplicated {id}\t{title}"); 0 }
                Err(e) => { eprintln!("flarium-notes: {e}"); 1 }
            }
        }
        Some("export") => {
            if args.get(1).map(|s| s.as_str()) == Some("--all") {
                let mut json = false;
                let mut out: Option<String> = None;
                let mut bad: Option<String> = None;
                for a in &args[2..] {
                    if a == "--json" { json = true; }
                    else if a.starts_with("--") {
                        bad = Some(format!("unknown export option: {a}"));
                        break;
                    } else if out.is_none() { out = Some(a.clone()); }
                    else {
                        bad = Some(format!("unexpected export argument: {a}"));
                        break;
                    }
                }
                if let Some(msg) = bad {
                    eprintln!("flarium-notes: {msg}");
                    exit(2);
                }
                match export_all(out.as_deref()) {
                    Ok(report) => print_export_all(&report, json),
                    Err(e) => { eprintln!("flarium-notes: {e}"); 1 }
                }
            } else {
                let Some(key) = args.get(1) else {
                    eprintln!("flarium-notes: export needs an id, title or --all"); exit(2);
                };
                match export_note(key, args.get(2).map(|s| s.as_str())) {
                    Ok(path) => { println!("exported {}", path.display()); 0 }
                    Err(e) => { eprintln!("flarium-notes: {e}"); 1 }
                }
            }
        }
        Some("import") => {
            let Some(file) = args.get(1) else {
                eprintln!("flarium-notes: import needs a .md or .txt file"); exit(2);
            };
            let title = if args.len() > 2 { Some(args[2..].join(" ")) } else { None };
            match import_note(file, title.as_deref()) {
                Ok((id, title)) => { println!("imported {id}\t{title}"); 0 }
                Err(e) => { eprintln!("flarium-notes: {e}"); 1 }
            }
        }
        Some("search") => {
            let Some(q) = args.get(1) else { eprintln!("flarium-notes: search needs text"); exit(2); };
            let q = q.to_lowercase();
            for n in load_notes() {
                if n.title.to_lowercase().contains(&q) || n.body.to_lowercase().contains(&q) {
                    println!("{}\t{}", n.id, n.title);
                }
            }
            0
        }
        Some("stats") => {
            let json = args.iter().any(|a| a == "--json");
            let key = args.get(1).filter(|a| a.as_str() != "--json");
            let notes = load_notes();
            let picked: Vec<&Note> = match key {
                Some(k) => match notes.iter().find(|n| &n.id == k)
                    .or_else(|| notes.iter().find(|n| n.title.eq_ignore_ascii_case(k))) {
                    Some(n) => vec![n],
                    None => { eprintln!("flarium-notes: note not found: {k}"); exit(1); }
                },
                None => notes.iter().collect(),
            };
            let (mut tw, mut tc, mut tl, mut tr) = (0usize, 0usize, 0usize, 0usize);
            if json { print!("{{\"notes\":["); }
            for (i, n) in picked.iter().enumerate() {
                let (words, chars, lines, reading) = note_stats(&n.body);
                tw += words; tc += chars; tl += lines; tr += reading;
                if json {
                    if i > 0 { print!(","); }
                    print!("{{\"id\":{},\"title\":{},\"words\":{},\"chars\":{},\"lines\":{},\"reading_seconds\":{},\"pinned\":{}}}",
                        json_escape(&n.id), json_escape(&n.title), words, chars, lines, reading, n.pinned);
                } else {
                    println!("{}\t{}\t{}", n.id, n.title, reading_label(words, reading));
                }
            }
            if json {
                println!("],\"totals\":{{\"notes\":{},\"words\":{},\"chars\":{},\"lines\":{},\"reading_seconds\":{}}}}}",
                    picked.len(), tw, tc, tl, tr);
            } else if key.is_none() {
                println!("{} notes, {}", picked.len(), reading_label(tw, tr));
            }
            0
        }
        Some("outline") => {
            let json = args.iter().any(|a| a == "--json");
            let Some(key) = args.get(1).filter(|a| a.as_str() != "--json") else {
                eprintln!("flarium-notes: outline needs a note id or title"); exit(2);
            };
            let notes = load_notes();
            let Some(n) = find_note(&notes, key) else {
                eprintln!("flarium-notes: note not found: {key}"); exit(1);
            };
            let headings = note_outline(&n.body);
            if json {
                print!("{{\"id\":{},\"title\":{},\"headings\":[",
                    json_escape(&n.id), json_escape(&n.title));
                for (i, (level, text, line)) in headings.iter().enumerate() {
                    if i > 0 { print!(","); }
                    print!("{{\"level\":{},\"text\":{},\"line\":{}}}",
                        level, json_escape(text), line);
                }
                println!("]}}");
            } else if headings.is_empty() {
                println!("{} has no headings yet (add a line starting with # )", n.title);
            } else {
                for (level, text, line) in &headings {
                    println!("{}{}  (line {})", "  ".repeat(level - 1), text, line);
                }
            }
            0
        }
        Some(other) => { eprintln!("flarium-notes: unknown command: {other}"); usage(); 2 }
    };
    if code != 0 { std::process::exit(code); }
}

fn exit(code: i32) -> ! { std::process::exit(code) }
