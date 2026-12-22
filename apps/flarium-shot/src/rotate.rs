//! Shot rotate: turn a sideways screenshot upright before sharing it.
//! Quarter turns only (90/180/270 degrees clockwise) so no resampling
//! ever blurs the shot; the original is never touched.

use std::fs;
use std::path::{Path, PathBuf};

use crate::png;
use crate::redact::{read_png, Image};

/// Parse a turn: 90, 180 or 270 (clockwise), with `right`/`left`/
/// `upside-down` as plain-words aliases. Anything else is refused by
/// name rather than guessed.
pub fn parse_turn(arg: &str) -> Result<u32, String> {
    match arg {
        "90" | "right" => Ok(90),
        "180" | "upside-down" => Ok(180),
        "270" | "left" => Ok(270),
        "0" | "360" => Err(format!(
            "turn {arg} leaves the shot as it is; pick 90, 180 or 270")),
        other => Err(format!(
            "turn must be 90, 180 or 270 (or right, upside-down, left), not '{other}'")),
    }
}

/// Rotate `img` by a quarter turn clockwise. 90/270 swap width/height.
pub fn rotate(img: &Image, degrees: u32) -> Image {
    let (w, h) = (img.width, img.height);
    let (nw, nh) = if degrees == 180 { (w, h) } else { (h, w) };
    let mut rgb = vec![0u8; (nw * nh * 3) as usize];
    for y in 0..h {
        for x in 0..w {
            let (nx, ny) = match degrees {
                90 => (h - 1 - y, x),
                180 => (w - 1 - x, h - 1 - y),
                _ => (y, w - 1 - x), // 270
            };
            let src = ((y * w + x) * 3) as usize;
            let dst = ((ny * nw + nx) * 3) as usize;
            rgb[dst..dst + 3].copy_from_slice(&img.rgb[src..src + 3]);
        }
    }
    Image { width: nw, height: nh, rgb }
}

pub fn default_rotated_out(input: &Path, degrees: u32) -> PathBuf {
    let stem = input.file_stem().and_then(|s| s.to_str()).unwrap_or("shot");
    input.with_file_name(format!("{stem}-rotated{degrees}.png"))
}

/// `flarium-shot rotate <in.png> <90|180|270> [out.png]`
pub fn cmd_rotate(input: &Path, turn: &str, out: Option<PathBuf>) -> i32 {
    let degrees = match parse_turn(turn) {
        Ok(d) => d,
        Err(e) => {
            eprintln!("flarium-shot: {e}");
            return 2;
        }
    };
    let out = out.unwrap_or_else(|| default_rotated_out(input, degrees));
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
    let turned = rotate(&img, degrees);
    if let Some(parent) = out.parent() {
        let _ = fs::create_dir_all(parent);
    }
    match png::write_png(&out, turned.width, turned.height, &turned.rgb) {
        Ok(()) => {
            println!(
                "rotated {degrees} degrees clockwise ({}x{} -> {}x{}) -> {} (original untouched)",
                img.width, img.height, turned.width, turned.height, out.display()
            );
            0
        }
        Err(e) => {
            eprintln!("flarium-shot: cannot write {}: {e}", out.display());
            1
        }
    }
}
