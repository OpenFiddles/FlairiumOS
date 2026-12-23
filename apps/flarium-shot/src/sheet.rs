//! Shot contact sheet: several shots in one grid so a thumbnail can be
//! picked at a glance. Each shot is fitted (never stretched, never
//! upscaled) into a square cell on baby sky blue, cells split by a
//! softened fiery gap; originals untouched. No text is burned in —
//! the command prints the numbered filename map instead.

use std::fs;
use std::path::{Path, PathBuf};

use crate::png;
use crate::redact::{read_png, Image};
use crate::resize::{box_resize, CropInfo};

pub const GAP: u32 = 4;
const FIERY: [u8; 3] = [0xf2, 0x76, 0x2e]; // #f2762e softened fiery orange
const SKY: [u8; 3] = [0xa9, 0xdd, 0xf5]; // #a9ddf5 baby sky blue

/// Fit `img` inside a `cell` x `cell` box, shape kept, never upscaled.
pub fn thumbnail(img: &Image, cell: u32) -> Image {
    let scale = (cell as f64 / img.width as f64)
        .min(cell as f64 / img.height as f64)
        .min(1.0);
    let w = ((img.width as f64 * scale).round() as u32).clamp(1, cell);
    let h = ((img.height as f64 * scale).round() as u32).clamp(1, cell);
    if w == img.width && h == img.height {
        return Image { width: w, height: h, rgb: img.rgb.clone() };
    }
    box_resize(img, CropInfo {
        x: 0, y: 0, w: img.width, h: img.height,
        left: 0, right: 0, top: 0, bottom: 0,
    }, w, h)
}

/// Lay thumbnails out row-major, centred in their cells.
pub fn sheet(thumbs: &[Image], cols: u32, cell: u32) -> Image {
    let rows = (thumbs.len() as u32).div_ceil(cols);
    let w = cols * cell + (cols - 1) * GAP;
    let h = rows * cell + (rows - 1) * GAP;
    let mut rgb = vec![0u8; (w * h * 3) as usize];
    for y in 0..h {
        for x in 0..w {
            let in_gap = (x % (cell + GAP)) >= cell || (y % (cell + GAP)) >= cell;
            let px = if in_gap { FIERY } else { SKY };
            let d = ((y * w + x) * 3) as usize;
            rgb[d..d + 3].copy_from_slice(&px);
        }
    }
    for (i, t) in thumbs.iter().enumerate() {
        let cx = (i as u32 % cols) * (cell + GAP) + (cell - t.width) / 2;
        let cy = (i as u32 / cols) * (cell + GAP) + (cell - t.height) / 2;
        for y in 0..t.height {
            let s = (y * t.width * 3) as usize;
            let d = (((cy + y) * w + cx) * 3) as usize;
            rgb[d..d + (t.width * 3) as usize]
                .copy_from_slice(&t.rgb[s..s + (t.width * 3) as usize]);
        }
    }
    Image { width: w, height: h, rgb }
}

fn same_file(a: &Path, b: &Path) -> bool {
    match (fs::canonicalize(a), fs::canonicalize(b)) {
        (Ok(x), Ok(y)) => x == y,
        _ => a == b,
    }
}

/// What one built sheet produced: the output file, its size, the summary
/// line and the numbered filename map. Shared by the CLI command and the
/// window action so both use the same sheet code and the same refusals.
pub struct SheetDone {
    pub out: PathBuf,
    pub width: u32,
    pub height: u32,
    pub message: String,
    pub map: Vec<String>,
}

/// Validate the inputs/options and build one contact sheet. On refusal
/// returns `(exit_code, message)` with the same words the command prints.
pub fn build_sheet(
    inputs: &[PathBuf],
    cols: Option<u32>,
    cell: u32,
    out: Option<PathBuf>,
) -> Result<SheetDone, (i32, String)> {
    if inputs.len() < 2 {
        return Err((2, "usage: flarium-shot sheet <in.png> <in.png>... [--cols <n>] [--cell <px>] [--out <out.png>]".into()));
    }
    if inputs.len() > 64 {
        return Err((2, format!("flarium-shot: sheet takes at most 64 shots, not {}", inputs.len())));
    }
    if !(16..=1024).contains(&cell) {
        return Err((2, format!("flarium-shot: --cell must be 16-1024 px, not {cell}")));
    }
    let cols = cols.unwrap_or_else(|| (inputs.len() as f64).sqrt().ceil() as u32);
    if cols == 0 || cols as usize > inputs.len() {
        return Err((2, format!("flarium-shot: --cols must be 1-{}, not {cols}", inputs.len())));
    }
    let out = out.unwrap_or_else(|| {
        let stem = inputs[0].file_stem().and_then(|s| s.to_str()).unwrap_or("shot");
        inputs[0].with_file_name(format!("{stem}-sheet.png"))
    });
    if inputs.iter().any(|p| same_file(p, &out)) {
        return Err((2, "flarium-shot: refusing to overwrite an original; pick a different --out".into()));
    }
    let mut thumbs = Vec::new();
    let mut map = Vec::new();
    for (n, p) in inputs.iter().enumerate() {
        match read_png(p) {
            Ok(img) => {
                map.push(format!("{}. {} ({}x{})", n + 1, p.display(), img.width, img.height));
                thumbs.push(thumbnail(&img, cell));
            }
            Err(e) => return Err((1, format!("flarium-shot: {e}"))),
        }
    }
    let img = sheet(&thumbs, cols, cell);
    if let Some(parent) = out.parent() { let _ = fs::create_dir_all(parent); }
    match png::write_png(&out, img.width, img.height, &img.rgb) {
        Ok(()) => {
            let message = format!(
                "sheet {} shots, {cols} across, {cell}px cells -> {} ({}x{}), originals untouched",
                inputs.len(), out.display(), img.width, img.height);
            Ok(SheetDone { out, width: img.width, height: img.height, message, map })
        }
        Err(e) => Err((1, format!("flarium-shot: cannot write {}: {e}", out.display()))),
    }
}

/// `flarium-shot sheet <in.png> <in.png>... [--cols <n>] [--cell <px>] [--out <out.png>]`
pub fn cmd_sheet(args: &[String]) -> i32 {
    let mut inputs: Vec<PathBuf> = Vec::new();
    let mut cols: Option<u32> = None;
    let mut cell: u32 = 320;
    let mut out: Option<PathBuf> = None;
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--cols" | "--cell" | "--out" => {
                let Some(v) = args.get(i + 1) else {
                    eprintln!("flarium-shot: {} needs a value", args[i]);
                    return 2;
                };
                match args[i].as_str() {
                    "--out" => out = Some(PathBuf::from(v)),
                    flag => {
                        let Ok(n) = v.parse::<u32>() else {
                            eprintln!("flarium-shot: {flag} must be a whole number, not {v}");
                            return 2;
                        };
                        if flag == "--cols" { cols = Some(n) } else { cell = n }
                    }
                }
                i += 2;
            }
            a if a.starts_with("--") => {
                eprintln!("flarium-shot: unknown sheet option: {a}");
                return 2;
            }
            a => { inputs.push(PathBuf::from(a)); i += 1; }
        }
    }
    match build_sheet(&inputs, cols, cell, out) {
        Ok(done) => {
            println!("{}", done.message);
            for line in &done.map { println!("{line}"); }
            0
        }
        Err((code, msg)) => {
            eprintln!("{msg}");
            code
        }
    }
}
