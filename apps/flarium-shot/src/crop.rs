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

// Crop-to-ratio: the largest rectangle of a chosen shape that fits the
// shot, for thumbnails (16:9), square posts (1:1), portrait (4:5) and
// stories (9:16) -- or any W:H. Centered by default; an anchor keeps
// one edge instead. Never stretches, never touches the original.
pub fn parse_ratio(raw: &str) -> Result<(u32, u32), String> {
    let named = match raw.to_ascii_lowercase().as_str() {
        "thumbnail" | "wide" => Some((16, 9)),
        "square" => Some((1, 1)),
        "portrait" => Some((4, 5)),
        "story" | "vertical" => Some((9, 16)),
        _ => None,
    };
    if let Some(r) = named { return Ok(r); }
    let bad = || format!("ratio {raw:?} is not W:H or thumbnail/square/portrait/story");
    let mut parts = raw.split([':', 'x', 'X', '/']);
    let w: u32 = parts.next().and_then(|s| s.parse().ok()).ok_or_else(bad)?;
    let h: u32 = parts.next().and_then(|s| s.parse().ok()).ok_or_else(bad)?;
    if parts.next().is_some() || w == 0 || h == 0 || w > 100 || h > 100 {
        return Err(bad());
    }
    Ok((w, h))
}

/// Largest (x, y, w, h) of ratio rw:rh inside the image. Anchor moves
/// the kept window to that edge on the axis that gets trimmed; the
/// other axis stays centered. Err when the ratio cannot fit even 1px.
pub fn ratio_rect(img: &Image, rw: u32, rh: u32, anchor: &str)
    -> Result<(u32, u32, u32, u32), String> {
    let (iw, ih) = (img.width as u64, img.height as u64);
    let (cw, ch) = if iw * rh as u64 > ih * rw as u64 {
        ((ih * rw as u64 / rh as u64) as u32, img.height)
    } else {
        (img.width, (iw * rh as u64 / rw as u64) as u32)
    };
    if cw == 0 || ch == 0 {
        return Err(format!(
            "ratio {rw}:{rh} does not fit a {}x{} shot even at one pixel",
            img.width, img.height));
    }
    let cx = (img.width - cw) / 2;
    let cy = (img.height - ch) / 2;
    let (x, y) = match anchor {
        "center" => (cx, cy),
        "left" => (0, cy),
        "right" => (img.width - cw, cy),
        "top" => (cx, 0),
        "bottom" => (cx, img.height - ch),
        other => return Err(format!(
            "anchor {other:?} is not center/left/right/top/bottom")),
    };
    Ok((x, y, cw, ch))
}

/// `flarium-shot crop-ratio <in.png> <W:H|thumbnail|square|portrait|story>
///  [out.png] [--anchor center|left|right|top|bottom]`
pub fn cmd_crop_ratio(args: &[String]) -> i32 {
    let (Some(input), Some(ratio_raw)) = (args.get(0), args.get(1)) else {
        eprintln!("usage: flarium-shot crop-ratio <in.png> <W:H|thumbnail|square|portrait|story> [out.png] [--anchor center|left|right|top|bottom]");
        return 2;
    };
    let input = Path::new(input);
    let (rw, rh) = match parse_ratio(ratio_raw) {
        Ok(r) => r,
        Err(e) => { eprintln!("flarium-shot: {e}"); return 2; }
    };
    let mut out: Option<PathBuf> = None;
    let mut anchor = "center".to_string();
    let mut i = 2;
    while i < args.len() {
        match args[i].as_str() {
            "--anchor" => {
                let Some(a) = args.get(i + 1) else {
                    eprintln!("flarium-shot: --anchor needs center/left/right/top/bottom");
                    return 2;
                };
                anchor = a.to_ascii_lowercase();
                i += 1;
            }
            flag if flag.starts_with("--") => {
                eprintln!("flarium-shot: unknown crop-ratio option: {flag}");
                return 2;
            }
            path if out.is_none() => out = Some(PathBuf::from(path)),
            extra => {
                eprintln!("flarium-shot: unexpected crop-ratio argument: {extra}");
                return 2;
            }
        }
        i += 1;
    }
    let out = out.unwrap_or_else(|| {
        let stem = input.file_stem().and_then(|s| s.to_str()).unwrap_or("shot");
        input.with_file_name(format!("{stem}-{rw}x{rh}.png"))
    });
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
        Err(e) => { eprintln!("flarium-shot: {e}"); return 1; }
    };
    let (x, y, w, h) = match ratio_rect(&img, rw, rh, &anchor) {
        Ok(r) => r,
        Err(e) => { eprintln!("flarium-shot: {e}"); return 2; }
    };
    let (cropped, _) = match crop(&img, x, y, w, h) {
        Ok(c) => c,
        Err(e) => { eprintln!("flarium-shot: {e}"); return 2; }
    };
    if let Some(parent) = out.parent() { let _ = fs::create_dir_all(parent); }
    match png::write_png(&out, cropped.width, cropped.height, &cropped.rgb) {
        Ok(()) => {
            let already = if (w, h) == (img.width, img.height) {
                " (already that shape; copy written)"
            } else { "" };
            println!("cropped to {rw}:{rh} ({anchor}) {x},{y},{w},{h}{already} -> {} (original untouched)",
                out.display());
            0
        }
        Err(e) => {
            eprintln!("flarium-shot: cannot write {}: {e}", out.display());
            1
        }
    }
}
