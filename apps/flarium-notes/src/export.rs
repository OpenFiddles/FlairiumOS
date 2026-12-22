//! Plain-file export and import for Flair Notes.
use std::fs;
use std::path::PathBuf;
use super::{find_note, json_escape, load_notes, load_trash, new_id, slug, write_note, Note};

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
pub fn export_note(key: &str, out_dir: Option<&str>) -> Result<PathBuf, String> {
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

pub struct ExportAllReport {
    exported: Vec<ExportItem>,
    skipped_trash: usize,
    bytes: u64,
    failed: Vec<String>,
}

/// Back up every live note at once: one plain Markdown file per note,
/// written with the same naming, overwrite and format rules as the
/// single export. Trashed notes stay out and are counted. A note that
/// cannot be written is named and the rest still go.
pub fn export_all(out_dir: Option<&str>) -> Result<ExportAllReport, String> {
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

pub fn print_export_all(report: &ExportAllReport, json: bool) -> i32 {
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
pub fn import_note(raw: &str, title: Option<&str>) -> Result<(String, String), String> {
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
