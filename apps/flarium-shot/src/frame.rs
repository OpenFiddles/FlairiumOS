//! Shot frame: baby-sky border padding around a screenshot for sharing.
//! Reuses redact's std-only PNG decoder; the original is never touched.
//! The frame is solid baby sky blue (#a9ddf5, the OpenFiddles balancing
//! colour) — no generated art, no watermark, nothing drawn over the shot.

use std::fs;
use std::path::{Path, PathBuf};

use crate::png;
use crate::redact::{read_png, Image};

/// Baby sky blue #a9ddf5.
pub const FRAME_RGB: [u8; 3] = [0xa9, 0xdd, 0xf5];
pub const MAX_PAD: u32 = 256;

/// Default pad scaled to the shot: a twentieth of the smaller side,
/// kept between 8 and 64 px so little shots still read as framed and
/// huge ones do not grow a billboard.
pub fn default_pad(img: &Image) -> u32 {
    (img.width.min(img.height) / 20).clamp(8, 64)
}

/// Pad `img` on every side with the frame colour.
pub fn frame(img: &Image, pad: u32) -> Result<Image, String> {
    if pad == 0 || pad > MAX_PAD {
        return Err(format!("frame pad must be 1..={MAX_PAD} px, got {pad}"));
    }
    let width = img.width + pad * 2;
    let height = img.height + pad * 2;
    let mut rgb = Vec::with_capacity((width * height * 3) as usize);
    for y in 0..height {
        for x in 0..width {
            if x >= pad && x < pad + img.width && y >= pad && y < pad + img.height {
                let i = (((y - pad) * img.width + (x - pad)) * 3) as usize;
                rgb.extend_from_slice(&img.rgb[i..i + 3]);
            } else {
                rgb.extend_from_slice(&FRAME_RGB);
            }
        }
    }
    Ok(Image { width, height, rgb })
}

pub fn default_framed_out(input: &Path) -> PathBuf {
    let stem = input.file_stem().and_then(|s| s.to_str()).unwrap_or("shot");
    input.with_file_name(format!("{stem}-framed.png"))
}

/// `flarium-shot frame <in.png> [pad] [out.png]`
/// A numeric second argument is the pad in px; a non-numeric one is the
/// output path (default pad).
pub fn cmd_frame(input: &Path, pad_arg: Option<&str>, out_arg: Option<PathBuf>) -> i32 {
    let (pad, out) = match pad_arg {
        Some(a) if a.chars().all(|c| c.is_ascii_digit()) && !a.is_empty() => {
            match a.parse::<u32>() {
                Ok(p) => (Some(p), out_arg),
                Err(_) => {
                    eprintln!("flarium-shot: frame pad {a:?} is too large");
                    return 2;
                }
            }
        }
        Some(a) if out_arg.is_some() => {
            eprintln!("usage: flarium-shot frame <in.png> [pad] [out.png]");
            return 2;
        }
        Some(a) => (None, Some(PathBuf::from(a))),
        None => (None, out_arg),
    };
    if let Some(p) = pad {
        if p == 0 || p > MAX_PAD {
            eprintln!("flarium-shot: frame pad must be 1..={MAX_PAD} px, got {p}");
            return 2;
        }
    }
    let out = out.unwrap_or_else(|| default_framed_out(input));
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
    let pad = pad.unwrap_or_else(|| default_pad(&img));
    let framed = match frame(&img, pad) {
        Ok(f) => f,
        Err(e) => {
            eprintln!("flarium-shot: {e}");
            return 2;
        }
    };
    if let Some(parent) = out.parent() {
        let _ = fs::create_dir_all(parent);
    }
    match png::write_png(&out, framed.width, framed.height, &framed.rgb) {
        Ok(()) => {
            println!(
                "framed {}x{} with {pad}px baby-sky border -> {}x{} {} (original untouched)",
                img.width, img.height, framed.width, framed.height, out.display()
            );
            0
        }
        Err(e) => {
            eprintln!("flarium-shot: cannot write {}: {e}", out.display());
            1
        }
    }
}
