//! Shot annotate: draw one arrow on a screenshot before sharing it.
//! Reuses redact's std-only PNG decoder; the original is never touched.
//! The arrow is softened fiery orange (#f2762e, accent only) over a
//! cream halo so it stays visible on light and dark screenshots alike.

use std::fs;
use std::path::{Path, PathBuf};

use crate::png;
use crate::redact::{read_png, Image};

const FIERY: [u8; 3] = [0xf2, 0x76, 0x2e];
const CREAM: [u8; 3] = [0xff, 0xf7, 0xed];

fn stamp(img: &mut Image, cx: i32, cy: i32, radius: i32, colour: [u8; 3]) {
    for y in cy - radius..=cy + radius {
        for x in cx - radius..=cx + radius {
            let (dx, dy) = (x - cx, y - cy);
            if dx * dx + dy * dy > radius * radius {
                continue;
            }
            if x < 0 || y < 0 || x >= img.width as i32 || y >= img.height as i32 {
                continue;
            }
            let i = (y as usize * img.width as usize + x as usize) * 3;
            img.rgb[i..i + 3].copy_from_slice(&colour);
        }
    }
}

fn draw_line(img: &mut Image, x1: f64, y1: f64, x2: f64, y2: f64, radius: i32, colour: [u8; 3]) {
    let steps = ((x2 - x1).abs().max((y2 - y1).abs()) * 2.0).ceil().max(1.0) as i32;
    for s in 0..=steps {
        let t = s as f64 / steps as f64;
        stamp(
            img,
            (x1 + (x2 - x1) * t).round() as i32,
            (y1 + (y2 - y1) * t).round() as i32,
            radius,
            colour,
        );
    }
}

/// Draw an arrow from (x1,y1) to the tip (x2,y2). Endpoints must be
/// inside the image and distinct; brush radius scales with the smaller
/// side so the arrow reads on a phone shot and a desktop shot alike.
pub fn draw_arrow(img: &mut Image, x1: u32, y1: u32, x2: u32, y2: u32) -> Result<i32, String> {
    for (label, x, y) in [("start", x1, y1), ("tip", x2, y2)] {
        if x >= img.width || y >= img.height {
            return Err(format!(
                "arrow {label} {x},{y} is outside the {}x{} image",
                img.width, img.height
            ));
        }
    }
    if x1 == x2 && y1 == y2 {
        return Err("arrow needs two different points (start and tip are the same)".into());
    }
    let radius = ((img.width.min(img.height) / 180) as i32).clamp(2, 6);
    let (x1, y1, x2, y2) = (x1 as f64, y1 as f64, x2 as f64, y2 as f64);
    let angle = (y2 - y1).atan2(x2 - x1);
    let head = (radius as f64 * 6.0).max(14.0);
    let wings: Vec<(f64, f64)> = [2.7f64, -2.7]
        .iter()
        .map(|off| (x2 + head * (angle + off).cos(), y2 + head * (angle + off).sin()))
        .collect();
    // Cream halo first (wider), then the fiery arrow over it.
    for (r, colour) in [(radius + 2, CREAM), (radius, FIERY)] {
        draw_line(img, x1, y1, x2, y2, r, colour);
        for &(wx, wy) in &wings {
            draw_line(img, x2, y2, wx, wy, r, colour);
        }
    }
    Ok(radius)
}

pub fn parse_arrow(s: &str) -> Result<(u32, u32, u32, u32), String> {
    let parts: Vec<&str> = s.split(',').collect();
    if parts.len() != 4 {
        return Err(format!("arrow must be x1,y1,x2,y2 (got {s:?})"));
    }
    let mut v = [0u32; 4];
    for (i, p) in parts.iter().enumerate() {
        v[i] = p
            .trim()
            .parse()
            .map_err(|_| format!("arrow must be x1,y1,x2,y2 numbers (got {s:?})"))?;
    }
    Ok((v[0], v[1], v[2], v[3]))
}

pub fn default_annotated_out(input: &Path) -> PathBuf {
    let stem = input.file_stem().and_then(|s| s.to_str()).unwrap_or("shot");
    input.with_file_name(format!("{stem}-annotated.png"))
}

/// `flarium-shot annotate <in.png> <x1,y1,x2,y2> [out.png]`
pub fn cmd_annotate(input: &Path, arrow: &str, out: Option<PathBuf>) -> i32 {
    let (x1, y1, x2, y2) = match parse_arrow(arrow) {
        Ok(a) => a,
        Err(e) => {
            eprintln!("flarium-shot: {e}");
            return 2;
        }
    };
    let out = out.unwrap_or_else(|| default_annotated_out(input));
    let same = match (fs::canonicalize(input), fs::canonicalize(&out)) {
        (Ok(a), Ok(b)) => a == b,
        _ => input == out.as_path(),
    };
    if same {
        eprintln!("flarium-shot: refusing to overwrite the original; pick a different output");
        return 2;
    }
    let mut img = match read_png(input) {
        Ok(i) => i,
        Err(e) => {
            eprintln!("flarium-shot: {e}");
            return 1;
        }
    };
    if let Err(e) = draw_arrow(&mut img, x1, y1, x2, y2) {
        eprintln!("flarium-shot: {e}");
        return 2;
    }
    if let Some(parent) = out.parent() {
        let _ = fs::create_dir_all(parent);
    }
    match png::write_png(&out, img.width, img.height, &img.rgb) {
        Ok(()) => {
            println!(
                "annotated arrow {x1},{y1} -> {x2},{y2} -> {} (original untouched)",
                out.display()
            );
            0
        }
        Err(e) => {
            eprintln!("flarium-shot: cannot write {}: {e}", out.display());
            1
        }
    }
}
