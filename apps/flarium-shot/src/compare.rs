//! Shot compare: before/after side by side so an edit's effect is
//! provable at a glance before sharing. No resampling — both shots are
//! pasted pixel-for-pixel either side of a softened fiery divider, the
//! shorter one padded underneath with baby sky blue; originals untouched.

use std::fs;
use std::path::{Path, PathBuf};

use crate::png;
use crate::redact::{read_png, Image};

pub const DIVIDER: u32 = 4;
const FIERY: [u8; 3] = [0xf2, 0x76, 0x2e]; // #f2762e softened fiery orange
const SKY: [u8; 3] = [0xa9, 0xdd, 0xf5]; // #a9ddf5 baby sky blue

/// Paste `before` and `after` side by side, top-aligned.
pub fn compare(before: &Image, after: &Image) -> Image {
    let w = before.width + DIVIDER + after.width;
    let h = before.height.max(after.height);
    let mut rgb = vec![0u8; (w * h * 3) as usize];
    for y in 0..h {
        for x in 0..w {
            let px = if x < before.width {
                if y < before.height {
                    let s = ((y * before.width + x) * 3) as usize;
                    [before.rgb[s], before.rgb[s + 1], before.rgb[s + 2]]
                } else {
                    SKY
                }
            } else if x < before.width + DIVIDER {
                FIERY
            } else {
                let ax = x - before.width - DIVIDER;
                if y < after.height {
                    let s = ((y * after.width + ax) * 3) as usize;
                    [after.rgb[s], after.rgb[s + 1], after.rgb[s + 2]]
                } else {
                    SKY
                }
            };
            let d = ((y * w + x) * 3) as usize;
            rgb[d..d + 3].copy_from_slice(&px);
        }
    }
    Image { width: w, height: h, rgb }
}

/// Changed-pixel count, only meaningful at identical sizes.
pub fn changed_pixels(before: &Image, after: &Image) -> Option<u64> {
    if before.width != after.width || before.height != after.height {
        return None;
    }
    Some(
        before
            .rgb
            .chunks_exact(3)
            .zip(after.rgb.chunks_exact(3))
            .filter(|(a, b)| a != b)
            .count() as u64,
    )
}

pub fn default_compare_out(before: &Path) -> PathBuf {
    let stem = before.file_stem().and_then(|s| s.to_str()).unwrap_or("shot");
    before.with_file_name(format!("{stem}-compare.png"))
}

fn same_file(a: &Path, b: &Path) -> bool {
    match (fs::canonicalize(a), fs::canonicalize(b)) {
        (Ok(x), Ok(y)) => x == y,
        _ => a == b,
    }
}

/// `flarium-shot compare <before.png> <after.png> [out.png]`
pub fn cmd_compare(before_path: &Path, after_path: &Path, out: Option<PathBuf>) -> i32 {
    let out = out.unwrap_or_else(|| default_compare_out(before_path));
    if same_file(before_path, &out) || same_file(after_path, &out) {
        eprintln!("flarium-shot: refusing to overwrite an original; pick a different output");
        return 2;
    }
    let before = match read_png(before_path) {
        Ok(i) => i,
        Err(e) => {
            eprintln!("flarium-shot: {e}");
            return 1;
        }
    };
    let after = match read_png(after_path) {
        Ok(i) => i,
        Err(e) => {
            eprintln!("flarium-shot: {e}");
            return 1;
        }
    };
    let sheet = compare(&before, &after);
    if let Some(parent) = out.parent() {
        let _ = fs::create_dir_all(parent);
    }
    match png::write_png(&out, sheet.width, sheet.height, &sheet.rgb) {
        Ok(()) => {
            match changed_pixels(&before, &after) {
                Some(n) => {
                    let total = (before.width as u64) * (before.height as u64);
                    let pct = if total == 0 { 0.0 } else { n as f64 * 100.0 / total as f64 };
                    println!(
                        "compare {}x{} vs {}x{} -> {} ({}x{}); {n} of {total} pixels changed ({pct:.1}%), originals untouched",
                        before.width, before.height, after.width, after.height,
                        out.display(), sheet.width, sheet.height
                    );
                }
                None => println!(
                    "compare {}x{} vs {}x{} -> {} ({}x{}); sizes differ, no pixel count, originals untouched",
                    before.width, before.height, after.width, after.height,
                    out.display(), sheet.width, sheet.height
                ),
            }
            0
        }
        Err(e) => {
            eprintln!("flarium-shot: cannot write {}: {e}", out.display());
            1
        }
    }
}
