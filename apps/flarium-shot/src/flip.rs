//! Shot flip: mirror a selfie or backwards-text shot before sharing it.
//! Horizontal or vertical only, so no resampling ever blurs the shot;
//! the original is never touched.

use std::fs;
use std::path::{Path, PathBuf};

use crate::png;
use crate::redact::{read_png, Image};

#[derive(Clone, Copy, PartialEq)]
pub enum Axis {
    Horizontal,
    Vertical,
}

/// Parse an axis: `horizontal`/`h`/`mirror` (left-right, fixes backwards
/// text) or `vertical`/`v` (top-bottom). Anything else is refused by
/// name rather than guessed.
pub fn parse_axis(arg: &str) -> Result<Axis, String> {
    match arg {
        "horizontal" | "h" | "mirror" => Ok(Axis::Horizontal),
        "vertical" | "v" => Ok(Axis::Vertical),
        other => Err(format!(
            "flip must be horizontal or vertical (or h, v, mirror), not '{other}'")),
    }
}

/// Mirror `img` along `axis`. Size never changes.
pub fn flip(img: &Image, axis: Axis) -> Image {
    let (w, h) = (img.width, img.height);
    let mut rgb = vec![0u8; (w * h * 3) as usize];
    for y in 0..h {
        for x in 0..w {
            let (nx, ny) = match axis {
                Axis::Horizontal => (w - 1 - x, y),
                Axis::Vertical => (x, h - 1 - y),
            };
            let src = ((y * w + x) * 3) as usize;
            let dst = ((ny * w + nx) * 3) as usize;
            rgb[dst..dst + 3].copy_from_slice(&img.rgb[src..src + 3]);
        }
    }
    Image { width: w, height: h, rgb }
}

pub fn default_flipped_out(input: &Path, axis: Axis) -> PathBuf {
    let stem = input.file_stem().and_then(|s| s.to_str()).unwrap_or("shot");
    let tag = if axis == Axis::Horizontal { "h" } else { "v" };
    input.with_file_name(format!("{stem}-flipped{tag}.png"))
}

/// `flarium-shot flip <in.png> <horizontal|vertical> [out.png]`
pub fn cmd_flip(input: &Path, axis_arg: &str, out: Option<PathBuf>) -> i32 {
    let axis = match parse_axis(axis_arg) {
        Ok(a) => a,
        Err(e) => {
            eprintln!("flarium-shot: {e}");
            return 2;
        }
    };
    let out = out.unwrap_or_else(|| default_flipped_out(input, axis));
    let same = match (fs::canonicalize(input), fs::canonicalize(&out)) {
        (Ok(a), Ok(b)) => a == b,
        _ => input == out.as_path(),
    };
    if same {
        eprintln!("flarium-shot: refusing to overwrite the original; pick a different output");
        return 2;
    }
    let img = match read_png(input) {
        Ok(i) => i,
        Err(e) => {
            eprintln!("flarium-shot: {e}");
            return 1;
        }
    };
    let mirrored = flip(&img, axis);
    if let Some(parent) = out.parent() {
        let _ = fs::create_dir_all(parent);
    }
    match png::write_png(&out, mirrored.width, mirrored.height, &mirrored.rgb) {
        Ok(()) => {
            let name = if axis == Axis::Horizontal { "horizontal" } else { "vertical" };
            println!(
                "flipped {name} ({}x{}) -> {} (original untouched)",
                img.width, img.height, out.display()
            );
            0
        }
        Err(e) => {
            eprintln!("flarium-shot: cannot write {}: {e}", out.display());
            1
        }
    }
}
