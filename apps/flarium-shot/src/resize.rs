//! Shot resize: make a screenshot smaller for a web page or a chat.
//! Plain box filter averages the source pixels that fall in each new
//! pixel. An exact `<width>x<height>` that does not fit the source shape
//! is cropped, never stretched. The original is never touched.

use std::fs;
use std::path::{Path, PathBuf};

use crate::json_escape;
use crate::png;
use crate::redact::{read_png, Image};

#[derive(Clone, Copy, PartialEq)]
pub struct Target {
    pub width: u32,
    pub height: Option<u32>,
}

/// Parse `<width>` or `<width>x<height>`. Zero or non-numeric sizes are
/// refused by name rather than guessed.
pub fn parse_target(arg: &str) -> Result<Target, String> {
    if let Some((w, h)) = arg.split_once('x') {
        let width = w.parse::<u32>().map_err(|_| {
            format!("resize size must be <width> or <width>x<height>, not '{arg}'")
        })?;
        let height = h.parse::<u32>().map_err(|_| {
            format!("resize size must be <width> or <width>x<height>, not '{arg}'")
        })?;
        if width == 0 {
            return Err("resize width must be at least 1, not 0".into());
        }
        if height == 0 {
            return Err("resize height must be at least 1, not 0".into());
        }
        Ok(Target { width, height: Some(height) })
    } else {
        let width = arg.parse::<u32>().map_err(|_| {
            format!("resize size must be <width> or <width>x<height>, not '{arg}'")
        })?;
        if width == 0 {
            return Err("resize width must be at least 1, not 0".into());
        }
        Ok(Target { width, height: None })
    }
}

/// Height of a copy at `width` that keeps the source shape.
pub fn shape_height(src_w: u32, src_h: u32, width: u32) -> u32 {
    let h = ((src_h as u64 * width as u64 + src_w as u64 / 2) / src_w as u64) as u32;
    h.max(1)
}

/// Which edge pairs were cropped to fit the target shape (if any).
#[derive(Clone, Copy, PartialEq)]
pub struct CropInfo {
    pub x: u32,
    pub y: u32,
    pub w: u32,
    pub h: u32,
    pub left: u32,
    pub right: u32,
    pub top: u32,
    pub bottom: u32,
}

impl CropInfo {
    pub fn cropped(&self) -> bool {
        self.left != 0 || self.right != 0 || self.top != 0 || self.bottom != 0
    }

    pub fn edges(&self) -> String {
        if self.top != 0 || self.bottom != 0 {
            format!(
                "cropped {}px from the top and {}px from the bottom",
                self.top, self.bottom
            )
        } else {
            format!(
                "cropped {}px from the left and {}px from the right",
                self.left, self.right
            )
        }
    }
}

/// Pick the centred source rectangle with the target's shape. The source
/// is never stretched: extra height becomes top/bottom crop, extra width
/// becomes left/right crop.
pub fn crop_for_shape(src_w: u32, src_h: u32, dst_w: u32, dst_h: u32) -> CropInfo {
    let lhs = dst_w as u64 * src_h as u64;
    let rhs = src_w as u64 * dst_h as u64;
    let (w, h) = if lhs == rhs {
        (src_w, src_h)
    } else if lhs > rhs {
        // Target is wider than the source: keep the full width and trim
        // the top and bottom.
        let keep_h = ((src_w as u64 * dst_h as u64 + dst_w as u64 / 2) / dst_w as u64) as u32;
        (src_w, keep_h.clamp(1, src_h))
    } else {
        // Target is taller than the source: keep the full height and trim
        // the left and right.
        let keep_w = ((src_h as u64 * dst_w as u64 + dst_h as u64 / 2) / dst_h as u64) as u32;
        (keep_w.clamp(1, src_w), src_h)
    };
    let x = (src_w - w) / 2;
    let y = (src_h - h) / 2;
    CropInfo {
        x,
        y,
        w,
        h,
        left: x,
        right: src_w - w - x,
        top: y,
        bottom: src_h - h - y,
    }
}

/// Plain box filter: average the source pixels in `box_` that overlap
/// each output pixel. When `box_` and the output have the same size this
/// is an exact copy.
pub fn box_resize(img: &Image, box_: CropInfo, out_w: u32, out_h: u32) -> Image {
    let mut rgb = vec![0u8; (out_w as usize) * (out_h as usize) * 3];
    let src_stride = img.width as usize * 3;
    let dst_stride = out_w as usize * 3;
    let cw = box_.w as f64;
    let ch = box_.h as f64;
    for dy in 0..out_h {
        let sy0 = box_.y as f64 + dy as f64 * ch / out_h as f64;
        let sy1 = box_.y as f64 + (dy + 1) as f64 * ch / out_h as f64;
        let y_start = sy0.floor() as u32;
        let y_end = (sy1.ceil() as u32).min(box_.y + box_.h);
        for dx in 0..out_w {
            let sx0 = box_.x as f64 + dx as f64 * cw / out_w as f64;
            let sx1 = box_.x as f64 + (dx + 1) as f64 * cw / out_w as f64;
            let x_start = sx0.floor() as u32;
            let x_end = (sx1.ceil() as u32).min(box_.x + box_.w);
            let mut sum = [0.0f64; 3];
            let mut weight = 0.0f64;
            for sy in y_start..y_end {
                let wy = (sy1.min(sy as f64 + 1.0) - sy0.max(sy as f64)).max(0.0);
                if wy == 0.0 {
                    continue;
                }
                let row = sy as usize * src_stride;
                for sx in x_start..x_end {
                    let wx = (sx1.min(sx as f64 + 1.0) - sx0.max(sx as f64)).max(0.0);
                    if wx == 0.0 {
                        continue;
                    }
                    let w = wx * wy;
                    let p = row + sx as usize * 3;
                    sum[0] += img.rgb[p] as f64 * w;
                    sum[1] += img.rgb[p + 1] as f64 * w;
                    sum[2] += img.rgb[p + 2] as f64 * w;
                    weight += w;
                }
            }
            let d = dy as usize * dst_stride + dx as usize * 3;
            if weight > 0.0 {
                for c in 0..3 {
                    rgb[d + c] = (sum[c] / weight).round().clamp(0.0, 255.0) as u8;
                }
            }
        }
    }
    Image { width: out_w, height: out_h, rgb }
}

pub fn default_resized_out(input: &Path, target: Target) -> PathBuf {
    let stem = input.file_stem().and_then(|s| s.to_str()).unwrap_or("shot");
    let tag = match target.height {
        Some(h) => format!("{}x{}", target.width, h),
        None => format!("{}", target.width),
    };
    input.with_file_name(format!("{stem}-{tag}.png"))
}

fn json_size_json(input: &Path, out: &Path, old_w: u32, old_h: u32, new_w: u32, new_h: u32, crop: CropInfo) -> String {
    let edges = if crop.cropped() { crop.edges() } else { String::new() };
    format!(
        "{{\"input\":{},\"output\":{},\"oldWidth\":{},\"oldHeight\":{},\"newWidth\":{},\"newHeight\":{},\"oldSize\":\"{old_w}x{old_h}\",\"newSize\":\"{new_w}x{new_h}\",\"cropped\":{},\"croppedLeft\":{},\"croppedRight\":{},\"croppedTop\":{},\"croppedBottom\":{}}}",
        json_escape(&input.display().to_string()),
        json_escape(&out.display().to_string()),
        old_w,
        old_h,
        new_w,
        new_h,
        json_escape(&edges),
        crop.left,
        crop.right,
        crop.top,
        crop.bottom,
    )
}

/// `flarium-shot resize <in.png> <width|WxH> [out.png] [--allow-larger] [--json]`
pub fn cmd_resize(args: &[String]) -> i32 {
    let mut allow_larger = false;
    let mut json = false;
    let mut positional: Vec<&str> = Vec::new();
    for arg in args {
        match arg.as_str() {
            "--allow-larger" => allow_larger = true,
            "--json" => json = true,
            s if s.starts_with("--") => {
                eprintln!("flarium-shot: unknown resize option: {s}");
                return 2;
            }
            s => positional.push(s),
        }
    }
    if positional.len() < 2 || positional.len() > 3 {
        eprintln!("usage: flarium-shot resize <in.png> <width|WxH> [out.png] [--allow-larger] [--json]");
        return 2;
    }
    let input = Path::new(positional[0]);
    let target = match parse_target(positional[1]) {
        Ok(t) => t,
        Err(e) => {
            eprintln!("flarium-shot: {e}");
            return 2;
        }
    };
    let out = positional
        .get(2)
        .map(PathBuf::from)
        .unwrap_or_else(|| default_resized_out(input, target));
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
    let out_h = target
        .height
        .unwrap_or_else(|| shape_height(img.width, img.height, target.width));
    if out_h == 0 || target.width == 0 {
        eprintln!("flarium-shot: resize width and height must be at least 1");
        return 2;
    }
    if !allow_larger && (target.width > img.width || out_h > img.height) {
        eprintln!(
            "flarium-shot: refusing to make the image larger ({}x{} -> {}x{}); pass --allow-larger to allow it",
            img.width, img.height, target.width, out_h
        );
        return 2;
    }
    let crop = if target.height.is_some() {
        crop_for_shape(img.width, img.height, target.width, out_h)
    } else {
        CropInfo {
            x: 0,
            y: 0,
            w: img.width,
            h: img.height,
            left: 0,
            right: 0,
            top: 0,
            bottom: 0,
        }
    };
    let resized = box_resize(&img, crop, target.width, out_h);
    if let Some(parent) = out.parent() {
        let _ = fs::create_dir_all(parent);
    }
    match png::write_png(&out, resized.width, resized.height, &resized.rgb) {
        Ok(()) => {
            if json {
                println!(
                    "{}",
                    json_size_json(input, &out, img.width, img.height, resized.width, resized.height, crop)
                );
            } else {
                let crop_note = if crop.cropped() {
                    format!("; {}", crop.edges())
                } else {
                    String::new()
                };
                println!(
                    "resized {}x{} -> {}x{}{} -> {} (original untouched)",
                    img.width,
                    img.height,
                    resized.width,
                    resized.height,
                    crop_note,
                    out.display()
                );
            }
            0
        }
        Err(e) => {
            eprintln!("flarium-shot: cannot write {}: {e}", out.display());
            1
        }
    }
}
