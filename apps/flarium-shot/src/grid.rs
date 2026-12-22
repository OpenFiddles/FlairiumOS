//! Shot grid: rule-of-thirds composition lines burned into a COPY of a
//! screenshot, so a shot can be checked for balance before sharing.
//! Reuses redact's std-only PNG decoder; the original is never touched.
//! Lines are softened fiery orange (#f2762e, the OpenFiddles accent)
//! over a cream halo so they stay visible on light and dark shots.

use std::fs;
use std::path::{Path, PathBuf};

use crate::png;
use crate::redact::{read_png, Image};

/// Softened fiery orange #f2762e.
pub const GRID_RGB: [u8; 3] = [0xf2, 0x76, 0x2e];
/// Cream halo under each line.
pub const HALO_RGB: [u8; 3] = [0xff, 0xf3, 0xe2];
/// A thirds grid needs room to mean anything.
pub const MIN_SIDE: u32 = 9;

/// Line thickness scaled to the shot: 1px on small shots, up to 4px on
/// large ones so the grid survives being shrunk for sharing.
pub fn line_thickness(img: &Image) -> u32 {
    (img.width.min(img.height) / 240).clamp(1, 4)
}

/// The two thirds positions along a side of length `side`.
pub fn thirds(side: u32) -> [u32; 2] {
    [side / 3, side * 2 / 3]
}

fn paint(img: &mut Image, x: u32, y: u32, rgb: [u8; 3]) {
    if x < img.width && y < img.height {
        let i = ((y * img.width + x) * 3) as usize;
        img.rgb[i..i + 3].copy_from_slice(&rgb);
    }
}

/// Draw the thirds grid over a copy of `img`. Halo first (one extra
/// pixel each side of every line), then the fiery line itself, so
/// crossings end up fiery and no halo pixel overwrites a line.
pub fn grid(img: &Image) -> Result<Image, String> {
    if img.width < MIN_SIDE || img.height < MIN_SIDE {
        return Err(format!(
            "shot is {}x{}; a thirds grid needs at least {MIN_SIDE}px on each side",
            img.width, img.height
        ));
    }
    let t = line_thickness(img);
    let mut out = Image { width: img.width, height: img.height, rgb: img.rgb.clone() };
    // (position, is_vertical)
    let lines: [(u32, bool); 4] = [
        (thirds(img.width)[0], true),
        (thirds(img.width)[1], true),
        (thirds(img.height)[0], false),
        (thirds(img.height)[1], false),
    ];
    for (rgb, grow) in [(HALO_RGB, 1u32), (GRID_RGB, 0u32)] {
        let span = t + grow * 2;
        for (pos, vertical) in lines {
            let start = pos.saturating_sub(t / 2 + grow);
            for off in 0..span {
                let at = start + off;
                if vertical {
                    for y in 0..img.height {
                        paint(&mut out, at, y, rgb);
                    }
                } else {
                    for x in 0..img.width {
                        paint(&mut out, x, at, rgb);
                    }
                }
            }
        }
    }
    Ok(out)
}

pub fn default_grid_out(input: &Path) -> PathBuf {
    let stem = input.file_stem().and_then(|s| s.to_str()).unwrap_or("shot");
    input.with_file_name(format!("{stem}-grid.png"))
}

/// `flarium-shot grid <in.png> [out.png]`
pub fn cmd_grid(input: &Path, out_arg: Option<PathBuf>) -> i32 {
    let out = out_arg.unwrap_or_else(|| default_grid_out(input));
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
    let gridded = match grid(&img) {
        Ok(g) => g,
        Err(e) => {
            eprintln!("flarium-shot: {e}");
            return 2;
        }
    };
    if let Some(parent) = out.parent() {
        let _ = fs::create_dir_all(parent);
    }
    match png::write_png(&out, gridded.width, gridded.height, &gridded.rgb) {
        Ok(()) => {
            println!(
                "thirds grid on {}x{} -> {} (original untouched)",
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
