//! Notebook-wide literal replace for Flair Notes.
use std::fs;
use std::path::PathBuf;
use super::{json_escape, load_notes, load_trash, notes_dir};

/// Write a note file's raw text without changing anything else: the new
/// bytes go to a temp file in the same folder, keep the original file's
/// permissions, and are renamed into place so a failed write leaves no
/// half-written note behind. Line endings are part of `text`, so they
/// stay exactly as they were.
fn write_note_raw(path: &PathBuf, text: &str) -> Result<(), String> {
    use std::io::Write;
    let dir = path.parent().map(|p| p.to_path_buf()).unwrap_or_else(notes_dir);
    let name = path.file_name().and_then(|s| s.to_str()).unwrap_or("note");
    let (tmp_path, mut f) = {
        let mut t = 0u32;
        loop {
            if t >= 1000 {
                return Err(format!("cannot write {}: no free temp file name", path.display()));
            }
            let cand = dir.join(format!(".{name}.{}.{}.tmp", std::process::id(), t));
            match fs::OpenOptions::new().write(true).create_new(true).open(&cand) {
                Ok(f) => break (cand, f),
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => { t += 1; continue; }
                Err(e) => return Err(format!("cannot write {}: {e}", path.display())),
            }
        }
    };
    let written = f.write_all(text.as_bytes()).and_then(|_| f.sync_all());
    drop(f);
    if let Err(e) = written {
        let _ = fs::remove_file(&tmp_path);
        return Err(format!("cannot write {}: {e}", path.display()));
    }
    if let Ok(meta) = fs::metadata(path) {
        let _ = fs::set_permissions(&tmp_path, meta.permissions());
    }
    if let Err(e) = fs::rename(&tmp_path, path) {
        let _ = fs::remove_file(&tmp_path);
        return Err(format!("cannot write {}: {e}", path.display()));
    }
    Ok(())
}

struct ReplaceEntry {
    id: String,
    title: String,
    places: usize,
}

pub struct ReplaceReport {
    dry_run: bool,
    changed: Vec<ReplaceEntry>,
    places: usize,
    skipped_trash: usize,
    failed: Vec<String>,
}

/// Preview or apply a literal find-and-replace across every live note.
/// Only the exact `<old>` text is replaced, in the note file's raw text
/// (title line and body alike), so line endings, trailing newlines and
/// every other byte stay exactly as they were. A note with no match is
/// never rewritten. Trashed notes stay out and are counted as skipped.
pub fn replace_in_notes(old: &str, new: &str, write: bool) -> Result<ReplaceReport, String> {
    if old.is_empty() {
        return Err("replace refuses an empty <old> text".into());
    }
    if old == new {
        return Err("replace refuses <old> equal to <new>".into());
    }
    let dir = notes_dir();
    let mut report = ReplaceReport {
        dry_run: !write,
        changed: Vec::new(),
        places: 0,
        skipped_trash: load_trash().len(),
        failed: Vec::new(),
    };
    for note in load_notes() {
        let path = dir.join(format!("{}.note", note.id));
        let text = match fs::read_to_string(&path) {
            Ok(t) => t,
            Err(e) => {
                report.failed.push(format!("cannot read {}: {e}", path.display()));
                continue;
            }
        };
        let places = text.matches(old).count();
        if places == 0 {
            continue;
        }
        if write {
            let updated = text.replace(old, new);
            if let Err(e) = write_note_raw(&path, &updated) {
                report.failed.push(e);
                continue;
            }
        }
        report.places += places;
        report.changed.push(ReplaceEntry {
            id: note.id.clone(),
            title: note.title.clone(),
            places,
        });
    }
    Ok(report)
}

pub fn print_replace_report(report: &ReplaceReport, json: bool) -> i32 {
    if json {
        let mut s = String::from("{");
        s.push_str(&format!("\"dry_run\":{},", report.dry_run));
        s.push_str(&format!("\"changed\":{},", report.changed.len()));
        s.push_str(&format!("\"places\":{},", report.places));
        s.push_str(&format!("\"skippedTrash\":{},", report.skipped_trash));
        s.push_str("\"notes\":[");
        for (i, n) in report.changed.iter().enumerate() {
            if i > 0 { s.push(','); }
            s.push_str(&format!("{{\"id\":{},\"title\":{},\"places\":{}}}",
                json_escape(&n.id), json_escape(&n.title), n.places));
        }
        s.push_str("],\"failed\":[");
        for (i, msg) in report.failed.iter().enumerate() {
            if i > 0 { s.push(','); }
            s.push_str(&json_escape(msg));
        }
        s.push_str("]}");
        println!("{s}");
    } else if report.dry_run {
        for n in &report.changed {
            println!("would change {}\t{}\t{} place(s)", n.id, n.title, n.places);
        }
        println!("dry run: would change {} place(s) in {} note(s), skipped {} trashed note(s), nothing was written",
            report.places, report.changed.len(), report.skipped_trash);
    } else {
        for n in &report.changed {
            println!("changed {}\t{}\t{} place(s)", n.id, n.title, n.places);
        }
        println!("changed {} place(s) in {} note(s), skipped {} trashed note(s)",
            report.places, report.changed.len(), report.skipped_trash);
    }
    for msg in &report.failed {
        eprintln!("flarium-notes: {msg}");
    }
    if report.failed.is_empty() { 0 } else { 1 }
}
