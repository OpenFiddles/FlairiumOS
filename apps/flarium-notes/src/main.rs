//! flarium-notes -- Flair Notes, the FlairiumOS notebook.
//! Std-only Rust backend: notes store + CLI + QML window via plasmawindowed.
use std::env;
use std::fs;
use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::path::PathBuf;
use std::process::Command;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::thread;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

mod export;
mod links;
mod replace;
mod tags;
mod trash;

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


/// Merge two live notes into one fresh note: each source becomes a
/// `## <title>` section separated by `---`, in the order given, so
/// where every line came from stays obvious. Both originals are left
/// untouched (deleting them afterwards is the owner's call, via the
/// undoable trash), and neither pin is copied. Without an explicit
/// title the merged note is "<a> + <b>", then "<a> + <b> 2", and so
/// on, so titles never collide; an explicit title another live note
/// already uses is refused, keeping title lookup unambiguous.
/// Merging a note with itself and merging a trashed note are refused.
/// Returns (new id, new title, source ids).
fn merge_notes(a_key: &str, b_key: &str, title: Option<&str>)
    -> Result<(String, String, Vec<String>), String> {
    let notes = load_notes();
    let a = find_note(&notes, a_key)
        .ok_or_else(|| format!("note not found: {a_key}"))?;
    let b = find_note(&notes, b_key)
        .ok_or_else(|| format!("note not found: {b_key}"))?;
    if a.id == b.id {
        return Err(format!("cannot merge \"{}\" with itself", a.title));
    }
    let taken = |t: &str| notes.iter().any(|n| n.title.eq_ignore_ascii_case(t));
    let title = match title.map(str::trim).filter(|t| !t.is_empty()) {
        Some(t) => {
            if t.contains('\n') || t.contains('\r') {
                return Err("a note title is one line".to_string());
            }
            if taken(t) {
                return Err(format!("another note is already called \"{t}\""));
            }
            t.to_string()
        }
        None => {
            let base = format!("{} + {}", a.title, b.title);
            let mut candidate = base.clone();
            let mut n = 2;
            while taken(&candidate) {
                candidate = format!("{base} {n}");
                n += 1;
            }
            candidate
        }
    };
    let section = |n: &Note| {
        let body = n.body.trim_end();
        if body.is_empty() {
            format!("## {}\n", n.title)
        } else {
            format!("## {}\n\n{body}\n", n.title)
        }
    };
    let body = format!("{}\n---\n\n{}", section(&a), section(&b));
    let id = new_id(&title);
    write_note(&id, &title, &body)
        .map_err(|e| format!("cannot merge {} + {}: {e}", a.id, b.id))?;
    Ok((id, title, vec![a.id, b.id]))
}

/// Rename a live note in place: only the title line changes. The id
/// deliberately stays the same, so its pin and anything referring to
/// the id keep working, and the body is preserved byte for byte after
/// the first line. Renaming to another live note's title is refused
/// (title lookup would turn ambiguous); renaming to its own title is
/// an honest no-op that touches nothing. Trashed notes cannot be
/// renamed; restore first, so trash stays trash.
/// Returns (id, old title, new title, changed).
fn rename_note(key: &str, title: &str) -> Result<(String, String, String, bool), String> {
    let title = title.trim();
    if title.is_empty() {
        return Err("rename needs a new title".to_string());
    }
    if title.contains('\n') || title.contains('\r') {
        return Err("a note title is one line".to_string());
    }
    let notes = load_notes();
    let note = find_note(&notes, key)
        .ok_or_else(|| format!("note not found: {key}"))?;
    if note.title == title {
        return Ok((note.id, note.title.clone(), title.to_string(), false));
    }
    if let Some(other) = notes.iter()
        .find(|n| n.id != note.id && n.title.eq_ignore_ascii_case(title)) {
        return Err(format!(
            "another note is already called \"{}\" ({})", other.title, other.id));
    }
    let path = notes_dir().join(format!("{}.note", note.id));
    let raw = fs::read_to_string(&path)
        .map_err(|e| format!("cannot read {}: {e}", note.id))?;
    let rest = match raw.split_once('\n') {
        Some((_, rest)) => format!("\n{rest}"),
        None => String::new(),
    };
    // Write beside then rename over, so a crash mid-write cannot
    // leave a half-written note behind.
    let tmp = notes_dir().join(format!(".rename-{}.tmp", note.id));
    fs::write(&tmp, format!("{title}{rest}"))
        .map_err(|e| format!("cannot rename {}: {e}", note.id))?;
    fs::rename(&tmp, &path).map_err(|e| {
        let _ = fs::remove_file(&tmp);
        format!("cannot rename {}: {e}", note.id)
    })?;
    Ok((note.id, note.title, title.to_string(), true))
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

/// Checklist progress in a note body: (done, total) for markdown task
/// lines (`- [ ]`, `- [x]`, also `*`/`+` bullets, any indent so nested
/// lists count). `[X]` counts as done. A task marker needs a space or
/// end-of-line after `]`, so `- [ ]foo` and inline `see - [ ]` are
/// plain text. Lines inside a fenced code block (``` or ~~~) never
/// count, so a pasted example cannot fake progress.
fn checklist_progress(body: &str) -> (usize, usize) {
    let (mut done, mut total) = (0usize, 0usize);
    let mut fence: Option<char> = None;
    for raw in body.lines() {
        let line = raw.trim_start_matches([' ', '\t']);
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
                Some(_) => {}
            }
            continue;
        }
        if fence.is_some() {
            continue;
        }
        let Some(rest) = line.strip_prefix(['-', '*', '+']) else { continue };
        let Some(rest) = rest.strip_prefix([' ', '\t']) else { continue };
        let rest = rest.trim_start_matches([' ', '\t']);
        let mark = if rest.starts_with("[ ]") {
            Some(false)
        } else if rest.starts_with("[x]") || rest.starts_with("[X]") {
            Some(true)
        } else {
            None
        };
        let Some(is_done) = mark else { continue };
        let after = &rest[3..];
        if !after.is_empty() && !after.starts_with([' ', '\t']) {
            continue;
        }
        total += 1;
        if is_done { done += 1; }
    }
    (done, total)
}

fn checklist_label(done: usize, total: usize) -> String {
    if total == 0 {
        String::new()
    } else {
        format!(", checklist {done}/{total} done")
    }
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

/// Parse a word-goal target: a positive whole number of words.
/// The CLI and the window share this rule and its refusal words.
fn parse_goal_target(raw: &str) -> Result<usize, String> {
    match raw.parse() {
        Ok(n) if n > 0 => Ok(n),
        _ => Err("goal target must be a positive whole number of words".to_string()),
    }
}

/// Word-goal progress: remaining words, floored (never capped) percent,
/// and whether the target is reached. Shared by the CLI and the window.
fn goal_progress(words: usize, target: usize) -> (usize, usize, bool) {
    let remaining = target.saturating_sub(words);
    let percent = words.saturating_mul(100) / target;
    (remaining, percent, words >= target)
}

fn goal_line(words: usize, target: usize, remaining: usize, percent: usize, reached: bool) -> String {
    if reached {
        format!("{words}/{target} words ({percent}%) — goal reached{}",
            if words > target { format!(", {} over", words - target) } else { String::new() })
    } else {
        format!("{words}/{target} words ({percent}%) — {remaining} to go")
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
       flarium-notes merge <id|title> <id|title> [--title <new title>] [--json]  (originals kept)\n\
       flarium-notes rename <id|title> <new title>  (same note, same id)\n\
       flarium-notes export <id|title> [output-dir]  (plain .md, never overwrites)\n\
       flarium-notes export --all [output-dir] [--json]  (back up every live note)\n\
       flarium-notes import <file.md|.txt> [title]  (bring a plain file back in)\n\
       flarium-notes search <text>\n\
       flarium-notes replace <old> <new> [--write] [--json]  (across live notes)\n\
       flarium-notes stats [id|title] [--json]  (words, reading time, checklist)\n\
       flarium-notes goal <id|title> <target-words> [--json]  (word-goal progress, read-only)\n\
       flarium-notes outline <id|title> [--json]  (headings + line numbers)\n\
       flarium-notes tags [tag] [--json]  (#tag index over live notes, read-only)\n\
       flarium-notes links [id|title] [--json]  ([[Title]] links + backlinks, read-only)\n\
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

fn data_json(notes: &[Note], file: Option<&OpenFile>, bridge_port: u16, bridge_token: &str) -> String {
    let mut s = String::from("{\"notes\":[");
    for (i, n) in notes.iter().enumerate() {
        if i > 0 { s.push(','); }
        let (words, _, _, reading_seconds) = note_stats(&n.body);
        let (checklist_done, checklist_total) = checklist_progress(&n.body);
        let note_tags: Vec<String> = tags::note_tags(&n.body).iter()
            .map(|t| json_escape(t)).collect();
        s.push_str(&format!("{{\"id\":{},\"title\":{},\"body\":{},\"words\":{},\"reading_seconds\":{},\"checklist_done\":{},\"checklist_total\":{},\"pinned\":{},\"tags\":[{}],\"links\":{},\"backlinks\":{}}}",
            json_escape(&n.id), json_escape(&n.title), json_escape(&n.body), words, reading_seconds, checklist_done, checklist_total, n.pinned, note_tags.join(","),
            links::window_links_json(notes, n), links::window_backlinks_json(notes, n)));
    }
    s.push_str("],\"trash\":[");
    for (i, n) in load_trash().iter().enumerate() {
        if i > 0 { s.push(','); }
        s.push_str(&format!("{{\"id\":{},\"title\":{}}}",
            json_escape(&n.id), json_escape(&n.title)));
    }
    s.push_str("],\"tags\":");
    s.push_str(&tags::window_tags_json(notes));
    s.push_str(",\"file\":");
    match file {
        Some(f) => s.push_str(&format!("{{\"path\":{},\"name\":{},\"body\":{}}}",
            json_escape(&f.path), json_escape(&f.name), json_escape(&f.body))),
        None => s.push_str("null"),
    }
    s.push_str(&format!(",\"bridgePort\":{},\"bridgeToken\":{}",
        bridge_port, json_escape(bridge_token)));
    s.push('}');
    s
}

/// Handle a window bridge request for the live editor text. Outline and
/// goal read the body the editor sends now, so edits show up on the
/// next open, and they use the same Rust rules as the CLI commands.
fn window_action_response(raw: &str) -> (String, i32) {
    let action = json_field(raw, "action").unwrap_or_default();
    match action.as_str() {
        "outline" => {
            let body = json_field(raw, "body").unwrap_or_default();
            let headings = note_outline(&body);
            let mut s = String::from("{\"ok\":true,\"headings\":[");
            for (i, (level, text, line)) in headings.iter().enumerate() {
                if i > 0 { s.push(','); }
                s.push_str(&format!("{{\"level\":{},\"text\":{},\"line\":{}}}",
                    level, json_escape(text), line));
            }
            s.push_str("]}");
            (s, 0)
        }
        "goal" => {
            let body = json_field(raw, "body").unwrap_or_default();
            let raw_target = json_field(raw, "target").unwrap_or_default();
            let target = match parse_goal_target(&raw_target) {
                Ok(t) => t,
                Err(e) => {
                    let msg = format!("flarium-notes: {e}");
                    return (format!("{{\"ok\":false,\"message\":{}}}", json_escape(&msg)), 2);
                }
            };
            let (words, _, _, _) = note_stats(&body);
            let (remaining, percent, reached) = goal_progress(words, target);
            let line = goal_line(words, target, remaining, percent, reached);
            (format!("{{\"ok\":true,\"words\":{},\"target\":{},\"remaining\":{},\"percent\":{},\"reached\":{},\"message\":{}}}",
                words, target, remaining, percent, reached, json_escape(&line)), 0)
        }
        other => {
            let msg = format!("flarium-notes: unknown action: {other}");
            (format!("{{\"ok\":false,\"message\":{}}}", json_escape(&msg)), 2)
        }
    }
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
    let (response, _) = window_action_response(&body);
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
            match trash::empty_trash(None, false, false) {
                Ok(report) => trash::print_empty_report(&report, false),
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
    let listener = match TcpListener::bind("127.0.0.1:0") {
        Ok(l) => l,
        Err(e) => { eprintln!("flarium-notes: cannot bind local bridge: {e}"); return 1; }
    };
    let port = match listener.local_addr() {
        Ok(a) => a.port(),
        Err(e) => { eprintln!("flarium-notes: cannot read bridge address: {e}"); return 1; }
    };
    let token = make_token();
    let notes = load_notes();
    let qml = template.replace("@FLARIUM_DATA@", &data_json(&notes, open_file.as_ref(), port, &token));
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
    let out = match Command::new("plasmawindowed").arg(PLUGIN).output() {
        Ok(o) => o,
        Err(e) => {
            eprintln!("flarium-notes: cannot start plasmawindowed: {e}");
            stop.store(true, Ordering::Relaxed);
            let _ = server.join();
            return 1;
        }
    };
    stop.store(true, Ordering::Relaxed);
    let _ = server.join();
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
                        match trash::parse_whole_days(v) {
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
                        match trash::parse_whole_days(v) {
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
                match trash::empty_trash(older, dry_run, json) {
                    Ok(report) => trash::print_empty_report(&report, json),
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

        Some("merge") => {
            let mut json = false;
            let mut title: Option<String> = None;
            let mut pos: Vec<String> = Vec::new();
            let mut bad: Option<String> = None;
            let mut i = 1;
            while i < args.len() {
                let a = &args[i];
                if a == "--json" {
                    json = true;
                } else if a == "--title" {
                    if i + 1 >= args.len() {
                        bad = Some("merge --title needs a new title".to_string());
                        break;
                    }
                    title = Some(args[i + 1..].join(" "));
                    break;
                } else if a.starts_with("--") {
                    bad = Some(format!("unknown merge option: {a}"));
                    break;
                } else {
                    pos.push(a.clone());
                }
                i += 1;
            }
            if let Some(msg) = bad {
                eprintln!("flarium-notes: {msg}");
                exit(2);
            }
            if pos.len() != 2 {
                eprintln!("flarium-notes: merge needs <id|title> <id|title> [--title <new title>] [--json]");
                exit(2);
            }
            match merge_notes(&pos[0], &pos[1], title.as_deref()) {
                Ok((id, title, sources)) => {
                    if json {
                        println!("{{\"id\":{},\"title\":{},\"sources\":[{},{}]}}",
                            json_escape(&id), json_escape(&title),
                            json_escape(&sources[0]), json_escape(&sources[1]));
                    } else {
                        println!("merged {id}\t{title}");
                    }
                    0
                }
                Err(e) => { eprintln!("flarium-notes: {e}"); 1 }
            }
        }
        Some("rename") => {
            let Some(key) = args.get(1) else {
                eprintln!("flarium-notes: rename needs an id or title and a new title"); exit(2);
            };
            if args.len() < 3 {
                eprintln!("flarium-notes: rename needs a new title"); exit(2);
            }
            let title = args[2..].join(" ");
            match rename_note(key, &title) {
                Ok((id, old, new, true)) => {
                    println!("renamed {id}\t{old} -> {new}"); 0
                }
                Ok((id, old, _, false)) => {
                    println!("{id} is already called \"{old}\""); 0
                }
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
                match export::export_all(out.as_deref()) {
                    Ok(report) => export::print_export_all(&report, json),
                    Err(e) => { eprintln!("flarium-notes: {e}"); 1 }
                }
            } else {
                let Some(key) = args.get(1) else {
                    eprintln!("flarium-notes: export needs an id, title or --all"); exit(2);
                };
                match export::export_note(key, args.get(2).map(|s| s.as_str())) {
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
            match export::import_note(file, title.as_deref()) {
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
        Some("replace") => {
            let mut write = false;
            let mut json = false;
            let mut end_opts = false;
            let mut pos: Vec<String> = Vec::new();
            let mut bad: Option<String> = None;
            for a in &args[1..] {
                if !end_opts && a == "--" {
                    end_opts = true;
                } else if !end_opts && a == "--write" {
                    write = true;
                } else if !end_opts && a == "--json" {
                    json = true;
                } else if !end_opts && a.starts_with("--") {
                    bad = Some(format!("unknown replace option: {a}"));
                    break;
                } else {
                    pos.push(a.clone());
                }
            }
            if let Some(msg) = bad {
                eprintln!("flarium-notes: {msg}");
                exit(2);
            }
            if pos.len() != 2 {
                eprintln!("flarium-notes: replace needs <old> <new> [--write] [--json]");
                exit(2);
            }
            if pos[0].is_empty() {
                eprintln!("flarium-notes: replace refuses an empty <old> text");
                exit(2);
            }
            if pos[0] == pos[1] {
                eprintln!("flarium-notes: replace refuses <old> equal to <new>");
                exit(2);
            }
            match replace::replace_in_notes(&pos[0], &pos[1], write) {
                Ok(report) => replace::print_replace_report(&report, json),
                Err(e) => { eprintln!("flarium-notes: {e}"); 1 }
            }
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
            let (mut tdone, mut ttotal) = (0usize, 0usize);
            if json { print!("{{\"notes\":["); }
            for (i, n) in picked.iter().enumerate() {
                let (words, chars, lines, reading) = note_stats(&n.body);
                let (done, total) = checklist_progress(&n.body);
                tw += words; tc += chars; tl += lines; tr += reading;
                tdone += done; ttotal += total;
                if json {
                    if i > 0 { print!(","); }
                    print!("{{\"id\":{},\"title\":{},\"words\":{},\"chars\":{},\"lines\":{},\"reading_seconds\":{},\"checklist_done\":{},\"checklist_total\":{},\"pinned\":{}}}",
                        json_escape(&n.id), json_escape(&n.title), words, chars, lines, reading, done, total, n.pinned);
                } else {
                    println!("{}\t{}\t{}{}", n.id, n.title,
                        reading_label(words, reading), checklist_label(done, total));
                }
            }
            if json {
                println!("],\"totals\":{{\"notes\":{},\"words\":{},\"chars\":{},\"lines\":{},\"reading_seconds\":{},\"checklist_done\":{},\"checklist_total\":{}}}}}",
                    picked.len(), tw, tc, tl, tr, tdone, ttotal);
            } else if key.is_none() {
                println!("{} notes, {}{}", picked.len(),
                    reading_label(tw, tr), checklist_label(tdone, ttotal));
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
        Some("goal") => {
            // Read-only word-goal progress: nothing is stored, the
            // target is given each time. Percent is floored and never
            // capped, so 150/100 honestly reads 150%, not 100%.
            let json = args.iter().any(|a| a == "--json");
            let pos: Vec<&String> = args[1..].iter().filter(|a| a.as_str() != "--json").collect();
            if pos.len() != 2 || args[1..].iter().any(|a| a.starts_with("--") && a.as_str() != "--json") {
                eprintln!("flarium-notes: goal needs a note id or title and a target word count");
                exit(2);
            }
            let target = match parse_goal_target(pos[1]) {
                Ok(n) => n,
                Err(e) => { eprintln!("flarium-notes: {e}"); exit(2); }
            };
            let notes = load_notes();
            let Some(n) = find_note(&notes, pos[0]) else {
                eprintln!("flarium-notes: note not found: {}", pos[0]); exit(1);
            };
            let (words, _, _, _) = note_stats(&n.body);
            let (remaining, percent, reached) = goal_progress(words, target);
            if json {
                println!("{{\"id\":{},\"title\":{},\"words\":{},\"target\":{},\"remaining\":{},\"percent\":{},\"reached\":{}}}",
                    json_escape(&n.id), json_escape(&n.title), words, target, remaining, percent, reached);
            } else {
                println!("{}: {}", n.title, goal_line(words, target, remaining, percent, reached));
            }
            0
        }
        Some("tags") => {
            let json = args.iter().any(|a| a == "--json");
            let pos: Vec<&String> = args[1..].iter().filter(|a| a.as_str() != "--json").collect();
            if pos.len() > 1 || args[1..].iter().any(|a| a.starts_with("--") && a.as_str() != "--json") {
                eprintln!("flarium-notes: tags takes at most one tag name");
                exit(2);
            }
            tags::run_tags(pos.first().map(|s| s.as_str()), json)
        }
        Some("links") => {
            let json = args.iter().any(|a| a == "--json");
            let pos: Vec<&String> = args[1..].iter().filter(|a| a.as_str() != "--json").collect();
            if pos.len() > 1 || args[1..].iter().any(|a| a.starts_with("--") && a.as_str() != "--json") {
                eprintln!("flarium-notes: links takes at most one note id or title");
                exit(2);
            }
            links::run_links(pos.first().map(|s| s.as_str()), json)
        }
        Some(other) => { eprintln!("flarium-notes: unknown command: {other}"); usage(); 2 }
    };
    if code != 0 { std::process::exit(code); }
}

fn exit(code: i32) -> ! { std::process::exit(code) }
