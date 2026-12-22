//! Shot crop: trim a screenshot to the good part before sharing it.
//! Reuses redact's std-only PNG decoder; the original is never touched.
//! A region hanging off the edge is clamped to the image and said so;
//! a region with nothing inside the image is refused by name.

use std::fs;
use std::path::{Path, PathBuf};

use crate::png;
use crate::redact::{parse_region, read_png, Image};

/// Crop `img` to x,y,w,h, clamped to the image. Returns the new image
/// and the rectangle actually used, or an error when the region misses
/// the image entirely.
pub fn crop(img: &Image, x: u32, y: u32, w: u32, h: u32) -> Result<(Image, (u32, u32, u32, u32)), String> {
    if x >= img.width || y >= img.height {
        return Err(format!(
            "crop region {x},{y},{w},{h} starts outside the {}x{} image; nothing to keep",
            img.width, img.height
        ));
    }
    let cw = w.min(img.width - x);
    let ch = h.min(img.height - y);
    let mut rgb = Vec::with_capacity((cw * ch * 3) as usize);
    for row in y..y + ch {
        let start = ((row * img.width + x) * 3) as usize;
        rgb.extend_from_slice(&img.rgb[start..start + (cw * 3) as usize]);
    }
    Ok((Image { width: cw, height: ch, rgb }, (x, y, cw, ch)))
}

pub fn default_cropped_out(input: &Path) -> PathBuf {
    let stem = input.file_stem().and_then(|s| s.to_str()).unwrap_or("shot");
    input.with_file_name(format!("{stem}-cropped.png"))
}

/// `flarium-shot crop <in.png> <x,y,w,h> [out.png]`
pub fn cmd_crop(input: &Path, region: &str, out: Option<PathBuf>) -> i32 {
    let (x, y, w, h) = match parse_region(region) {
        Ok(r) => r,
        Err(e) => {
            eprintln!("flarium-shot: {e}");
            return 2;
        }
    };
    let out = out.unwrap_or_else(|| default_cropped_out(input));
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
    let (cropped, (cx, cy, cw, ch)) = match crop(&img, x, y, w, h) {
        Ok(c) => c,
        Err(e) => {
            eprintln!("flarium-shot: {e}");
            return 2;
        }
    };
    if let Some(parent) = out.parent() {
        let _ = fs::create_dir_all(parent);
    }
    match png::write_png(&out, cropped.width, cropped.height, &cropped.rgb) {
        Ok(()) => {
            let note = if (cw, ch) != (w, h) { " (clamped to the image edge)" } else { "" };
            println!(
                "cropped {cx},{cy},{cw},{ch}{note} -> {} (original untouched)",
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
