//! Shot discard: move a bad shot to the freedesktop trash.
//!
//! Never deletes permanently. Only .png files directly inside the shot
//! folder are accepted. The same function serves the CLI and the window
//! action, so both use one path and one set of refusals.
use crate::{epoch, json_escape, shot_dir};
use std::env;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::time::SystemTime;

pub struct DiscardDone {
    pub source: PathBuf,
    pub trashed: PathBuf,
    pub trashinfo: PathBuf,
}

fn xdg_data_home() -> PathBuf {
    if let Ok(d) = env::var("XDG_DATA_HOME") {
        if !d.is_empty() { return PathBuf::from(d); }
    }
    let home = env::var("HOME").unwrap_or_else(|_| "/tmp".into());
    PathBuf::from(home).join(".local/share")
}

fn trash_root() -> PathBuf {
    xdg_data_home().join("Trash")
}

/// Validate that `input` is a .png file directly inside the shot folder.
/// Returns the canonical path of the shot on success.
fn validate_shot(input: &Path) -> Result<PathBuf, (i32, String)> {
    let meta = fs::symlink_metadata(input).map_err(|_| {
        (2, format!(
            "flarium-shot: refusing to discard {}: not a readable file",
            input.display()
        ))
    })?;
    if !meta.is_file() {
        return Err((2, format!(
            "flarium-shot: refusing to discard {}: not a regular file",
            input.display()
        )));
    }
    let is_png = input.extension().and_then(|e| e.to_str())
        .map(|e| e.eq_ignore_ascii_case("png"))
        .unwrap_or(false);
    if !is_png {
        return Err((2, format!(
            "flarium-shot: refusing to discard {}: only .png shots can be discarded",
            input.display()
        )));
    }
    let canon = fs::canonicalize(input).map_err(|e| {
        (2, format!("flarium-shot: cannot resolve {}: {e}", input.display()))
    })?;
    let dir = fs::canonicalize(shot_dir()).map_err(|e| {
        (2, format!(
            "flarium-shot: shot folder {} is not readable: {e}",
            shot_dir().display()
        ))
    })?;
    if canon.parent() != Some(dir.as_path()) {
        return Err((2, format!(
            "flarium-shot: refusing to discard {}: not a .png inside the shot folder {}",
            input.display(), dir.display()
        )));
    }
    Ok(canon)
}

/// URL-encode a path for the trashinfo Path field: keep unreserved
/// characters and '/', encode everything else as %XX.
fn percent_encode(s: &str) -> String {
    let mut out = String::new();
    for b in s.bytes() {
        let keep = b.is_ascii_alphanumeric()
            || matches!(b, b'-' | b'_' | b'.' | b'~' | b'/');
        if keep {
            out.push(b as char);
        } else {
            out.push_str(&format!("%{:02X}", b));
        }
    }
    out
}

/// Format an epoch timestamp as YYYY-MM-DDTHH:MM:SS (UTC), the
/// documented DeletionDate shape.
fn iso_date(secs: u64) -> String {
    let days = (secs / 86400) as i64;
    let rem = secs % 86400;
    let (hh, mm, ss) = (rem / 3600, (rem % 3600) / 60, rem % 60);
    let z = days + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let mut y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = mp + if mp < 10 { 3 } else { -9 };
    if m <= 2 { y += 1; }
    format!("{:04}-{:02}-{:02}T{:02}:{:02}:{:02}", y, m, d, hh, mm, ss)
}

/// Pick a free name in the trash: foo.png, then foo.1.png, foo.2.png...
fn free_trash_name(files_dir: &Path, info_dir: &Path, name: &str) -> String {
    let (stem, ext) = match name.rfind('.') {
        Some(i) if i > 0 => (&name[..i], &name[i..]),
        _ => (name, ""),
    };
    let mut n = 0u64;
    loop {
        let cand = if n == 0 {
            name.to_string()
        } else {
            format!("{stem}.{n}{ext}")
        };
        let candidate_info = info_dir.join(format!("{cand}.trashinfo"));
        if !files_dir.join(&cand).exists() && !candidate_info.exists() {
            return cand;
        }
        n += 1;
    }
}

fn write_atomic(path: &Path, content: &str) -> io::Result<()> {
    let tmp = path.with_file_name(format!(
        ".{}.tmp-{}-{}",
        path.file_name().and_then(|n| n.to_str()).unwrap_or("trashinfo"),
        std::process::id(),
        SystemTime::now().duration_since(SystemTime::UNIX_EPOCH)
            .map(|d| d.as_nanos()).unwrap_or(0)
    ));
    if let Err(e) = fs::write(&tmp, content) {
        let _ = fs::remove_file(&tmp);
        return Err(e);
    }
    if let Err(e) = fs::rename(&tmp, path) {
        let _ = fs::remove_file(&tmp);
        return Err(e);
    }
    Ok(())
}

pub fn discard_shot(input: &Path) -> Result<DiscardDone, (i32, String)> {
    let source = validate_shot(input)?;
    let name = source.file_name().and_then(|n| n.to_str())
        .ok_or_else(|| (2, "flarium-shot: shot has no usable file name".to_string()))?
        .to_string();

    let root = trash_root();
    let files_dir = root.join("files");
    let info_dir = root.join("info");
    fs::create_dir_all(&files_dir).map_err(|e| {
        (1, format!("flarium-shot: cannot create trash folder {}: {e}", files_dir.display()))
    })?;
    fs::create_dir_all(&info_dir).map_err(|e| {
        (1, format!("flarium-shot: cannot create trash info folder {}: {e}", info_dir.display()))
    })?;

    let target_name = free_trash_name(&files_dir, &info_dir, &name);
    let trashed = files_dir.join(&target_name);
    let info_path = info_dir.join(format!("{target_name}.trashinfo"));

    // Move the shot into the trash. Same filesystem: rename. Across
    // filesystems: copy to a temp in files/ then rename into place.
    let cross_copy;
    match fs::rename(&source, &trashed) {
        Ok(()) => cross_copy = None,
        Err(e) if e.raw_os_error() == Some(18) => {
            let tmp = files_dir.join(format!(
                ".{target_name}.part-{}-{}",
                std::process::id(), epoch()
            ));
            if let Err(copy_err) = fs::copy(&source, &tmp) {
                let _ = fs::remove_file(&tmp);
                return Err((1, format!(
                    "flarium-shot: discard failed: could not copy {} to the trash: {copy_err}",
                    source.display()
                )));
            }
            if let Err(ren_err) = fs::rename(&tmp, &trashed) {
                let _ = fs::remove_file(&tmp);
                return Err((1, format!(
                    "flarium-shot: discard failed: could not place {} in the trash: {ren_err}",
                    source.display()
                )));
            }
            cross_copy = Some(());
        }
        Err(e) => {
            return Err((1, format!(
                "flarium-shot: discard failed: could not move {} to the trash: {e}",
                source.display()
            )));
        }
    }

    let path_field = source.to_string_lossy();
    let info_body = format!(
        "[Trash Info]\nPath={}\nDeletionDate={}\n",
        percent_encode(&path_field),
        iso_date(epoch())
    );
    if let Err(e) = write_atomic(&info_path, &info_body) {
        // No half state: undo the trashed file and keep the original.
        if cross_copy.is_none() {
            let _ = fs::rename(&trashed, &source);
        } else {
            let _ = fs::remove_file(&trashed);
        }
        return Err((1, format!(
            "flarium-shot: discard failed: could not write trash info {}: {e}; {} was left in place",
            info_path.display(), source.display()
        )));
    }

    // Cross-filesystem move only: drop the source now that the trash
    // copy and its info are in place.
    if cross_copy.is_some() {
        if let Err(e) = fs::remove_file(&source) {
            let _ = fs::remove_file(&trashed);
            let _ = fs::remove_file(&info_path);
            return Err((1, format!(
                "flarium-shot: discard failed: could not finish moving {}: {e}",
                source.display()
            )));
        }
    }

    Ok(DiscardDone { source, trashed, trashinfo: info_path })
}

pub fn cmd_discard(input: &Path, json: bool) -> i32 {
    match discard_shot(input) {
        Ok(done) => {
            if json {
                println!(
                    "{{\"ok\":true,\"source\":{},\"trashed\":{},\"trashinfo\":{}}}",
                    json_escape(&done.source.display().to_string()),
                    json_escape(&done.trashed.display().to_string()),
                    json_escape(&done.trashinfo.display().to_string()),
                );
            } else {
                println!(
                    "discarded {} -> trash {} (info {})",
                    done.source.display(),
                    done.trashed.display(),
                    done.trashinfo.display(),
                );
            }
            0
        }
        Err((code, msg)) => {
            eprintln!("{msg}");
            if json {
                println!(
                    "{{\"ok\":false,\"error\":{}}}",
                    json_escape(&msg),
                );
            }
            code
        }
    }
}
