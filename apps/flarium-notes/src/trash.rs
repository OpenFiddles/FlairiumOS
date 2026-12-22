//! Trash listing and emptying helpers for Flair Notes.
use std::fs;
use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};
use super::{json_escape, load_pins, trash_dir, write_pins};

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

pub struct EmptyReport {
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
pub fn empty_trash(older_than_days: Option<u64>, dry_run: bool, json: bool) -> Result<EmptyReport, String> {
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

pub fn parse_whole_days(raw: &str) -> Option<u64> {
    if raw.is_empty() || !raw.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    raw.parse::<u64>().ok()
}

pub fn print_empty_report(report: &EmptyReport, json: bool) -> i32 {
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
