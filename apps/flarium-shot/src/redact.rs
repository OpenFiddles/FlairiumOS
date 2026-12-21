//! Shot redact: pixelate a rectangle of a screenshot before sharing it.
//! Std-only PNG decode (8-bit gray/gray+alpha/RGB/RGBA, non-interlaced,
//! all scanline filters, stored/fixed/dynamic deflate) + the existing
//! PNG writer. The original file is never touched; pixelation (block
//! averages) is used instead of blur because blurred text can sometimes
//! be recovered, averaged blocks cannot.

use std::fs;
use std::path::{Path, PathBuf};

use crate::png;

// ---- inflate (RFC 1951) -------------------------------------------------

struct Bits<'a> {
    data: &'a [u8],
    pos: usize,
    bit: u32,
}

impl<'a> Bits<'a> {
    fn get(&mut self, n: u32) -> Result<u32, String> {
        let mut v = 0u32;
        for i in 0..n {
            if self.pos >= self.data.len() {
                return Err("compressed data ends early".into());
            }
            let b = (self.data[self.pos] >> self.bit) & 1;
            v |= (b as u32) << i;
            self.bit += 1;
            if self.bit == 8 {
                self.bit = 0;
                self.pos += 1;
            }
        }
        Ok(v)
    }
    fn align(&mut self) {
        if self.bit != 0 {
            self.bit = 0;
            self.pos += 1;
        }
    }
}

struct Huffman {
    counts: [u16; 16],
    symbols: Vec<u16>,
}

impl Huffman {
    fn new(lengths: &[u8]) -> Huffman {
        let mut counts = [0u16; 16];
        for &l in lengths {
            counts[l as usize] += 1;
        }
        counts[0] = 0;
        let mut offsets = [0u16; 16];
        for i in 1..16 {
            offsets[i] = offsets[i - 1] + counts[i - 1];
        }
        let mut symbols = vec![0u16; lengths.iter().filter(|&&l| l > 0).count()];
        for (sym, &l) in lengths.iter().enumerate() {
            if l > 0 {
                symbols[offsets[l as usize] as usize] = sym as u16;
                offsets[l as usize] += 1;
            }
        }
        Huffman { counts, symbols }
    }
    fn decode(&self, bits: &mut Bits) -> Result<u16, String> {
        let (mut code, mut first, mut index) = (0i32, 0i32, 0i32);
        for len in 1..16 {
            code |= bits.get(1)? as i32;
            let count = self.counts[len] as i32;
            if code - first < count {
                return Ok(self.symbols[(index + (code - first)) as usize]);
            }
            index += count;
            first = (first + count) << 1;
            code <<= 1;
        }
        Err("bad Huffman code in compressed data".into())
    }
}

const LENGTH_BASE: [usize; 29] = [
    3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83, 99, 115, 131,
    163, 195, 227, 258,
];
const LENGTH_EXTRA: [u32; 29] = [
    0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0,
];
const DIST_BASE: [usize; 30] = [
    1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537,
    2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577,
];
const DIST_EXTRA: [u32; 30] = [
    0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13,
    13,
];

fn inflate_block(
    bits: &mut Bits,
    lit: &Huffman,
    dist: &Huffman,
    out: &mut Vec<u8>,
) -> Result<(), String> {
    loop {
        let sym = lit.decode(bits)?;
        match sym {
            0..=255 => out.push(sym as u8),
            256 => return Ok(()),
            257..=285 => {
                let i = (sym - 257) as usize;
                let len = LENGTH_BASE[i] + bits.get(LENGTH_EXTRA[i])? as usize;
                let dsym = dist.decode(bits)? as usize;
                if dsym >= 30 {
                    return Err("bad distance code in compressed data".into());
                }
                let d = DIST_BASE[dsym] + bits.get(DIST_EXTRA[dsym])? as usize;
                if d > out.len() {
                    return Err("compressed data refers back past its start".into());
                }
                let start = out.len() - d;
                for k in 0..len {
                    let b = out[start + k];
                    out.push(b);
                }
            }
            _ => return Err("bad literal/length code in compressed data".into()),
        }
    }
}

fn inflate(data: &[u8]) -> Result<Vec<u8>, String> {
    // zlib wrapper: 2 header bytes, adler32 tail (not verified; PNG chunk
    // CRCs already cover the compressed bytes).
    if data.len() < 2 {
        return Err("compressed data too short".into());
    }
    let mut bits = Bits { data: &data[2..], pos: 0, bit: 0 };
    let mut out = Vec::new();
    loop {
        let last = bits.get(1)?;
        match bits.get(2)? {
            0 => {
                bits.align();
                if bits.pos + 4 > bits.data.len() {
                    return Err("stored block ends early".into());
                }
                let len = u16::from_le_bytes([bits.data[bits.pos], bits.data[bits.pos + 1]]) as usize;
                bits.pos += 4;
                if bits.pos + len > bits.data.len() {
                    return Err("stored block ends early".into());
                }
                out.extend_from_slice(&bits.data[bits.pos..bits.pos + len]);
                bits.pos += len;
            }
            1 => {
                let mut lit_len = [8u8; 288];
                lit_len[144..256].fill(9);
                lit_len[256..280].fill(7);
                let dist_len = [5u8; 32];
                inflate_block(&mut bits, &Huffman::new(&lit_len), &Huffman::new(&dist_len), &mut out)?;
            }
            2 => {
                let hlit = bits.get(5)? as usize + 257;
                let hdist = bits.get(5)? as usize + 1;
                let hclen = bits.get(4)? as usize + 4;
                const ORDER: [usize; 19] = [
                    16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15,
                ];
                let mut code_len = [0u8; 19];
                for &idx in ORDER.iter().take(hclen) {
                    code_len[idx] = bits.get(3)? as u8;
                }
                let code = Huffman::new(&code_len);
                let total = hlit + hdist;
                let mut lengths = Vec::with_capacity(total);
                while lengths.len() < total {
                    match code.decode(&mut bits)? {
                        s @ 0..=15 => lengths.push(s as u8),
                        16 => {
                            let prev = *lengths.last().ok_or("repeat with nothing before it")?;
                            let n = 3 + bits.get(2)? as usize;
                            lengths.extend(std::iter::repeat(prev).take(n));
                        }
                        17 => {
                            let n = 3 + bits.get(3)? as usize;
                            lengths.extend(std::iter::repeat(0).take(n));
                        }
                        18 => {
                            let n = 11 + bits.get(7)? as usize;
                            lengths.extend(std::iter::repeat(0).take(n));
                        }
                        _ => return Err("bad code-length code".into()),
                    }
                }
                if lengths.len() != total {
                    return Err("code lengths overrun".into());
                }
                let lit = Huffman::new(&lengths[..hlit]);
                let dist = Huffman::new(&lengths[hlit..]);
                inflate_block(&mut bits, &lit, &dist, &mut out)?;
            }
            _ => return Err("reserved deflate block type".into()),
        }
        if last == 1 {
            return Ok(out);
        }
    }
}

// ---- PNG decode ----------------------------------------------------------

pub struct Image {
    pub width: u32,
    pub height: u32,
    pub rgb: Vec<u8>, // width*height*3
}

fn paeth(a: i32, b: i32, c: i32) -> u8 {
    let p = a + b - c;
    let (pa, pb, pc) = ((p - a).abs(), (p - b).abs(), (p - c).abs());
    if pa <= pb && pa <= pc {
        a as u8
    } else if pb <= pc {
        b as u8
    } else {
        c as u8
    }
}

pub fn read_png(path: &Path) -> Result<Image, String> {
    let data = fs::read(path).map_err(|e| format!("cannot read {}: {e}", path.display()))?;
    if data.len() < 8 || data[..8] != [137, 80, 78, 71, 13, 10, 26, 10] {
        return Err(format!("{} is not a PNG file", path.display()));
    }
    let (mut width, mut height, mut depth, mut color, mut interlace) = (0u32, 0u32, 0u8, 0u8, 0u8);
    let mut idat = Vec::new();
    let mut pos = 8usize;
    while pos + 12 <= data.len() {
        let len = u32::from_be_bytes(data[pos..pos + 4].try_into().unwrap()) as usize;
        let kind = &data[pos + 4..pos + 8];
        let body = data
            .get(pos + 8..pos + 8 + len)
            .ok_or("PNG chunk runs past the end of the file")?;
        match kind {
            b"IHDR" => {
                if len < 13 {
                    return Err("PNG header too short".into());
                }
                width = u32::from_be_bytes(body[0..4].try_into().unwrap());
                height = u32::from_be_bytes(body[4..8].try_into().unwrap());
                depth = body[8];
                color = body[9];
                interlace = body[12];
            }
            b"IDAT" => idat.extend_from_slice(body),
            b"IEND" => break,
            _ => {}
        }
        pos += 12 + len;
    }
    if width == 0 || height == 0 {
        return Err("PNG has no size".into());
    }
    if depth != 8 {
        return Err(format!("only 8-bit PNGs can be redacted (this one is {depth}-bit)"));
    }
    if interlace != 0 {
        return Err("interlaced PNGs cannot be redacted yet".into());
    }
    let channels = match color {
        0 => 1, // gray
        2 => 3, // RGB
        4 => 2, // gray+alpha
        6 => 4, // RGBA
        3 => return Err("palette PNGs cannot be redacted yet".into()),
        _ => return Err(format!("unknown PNG colour type {color}")),
    };
    let raw = inflate(&idat)?;
    let stride = width as usize * channels;
    if raw.len() < (stride + 1) * height as usize {
        return Err("PNG pixel data ends early".into());
    }
    let mut pixels = vec![0u8; stride * height as usize];
    for y in 0..height as usize {
        let filter = raw[y * (stride + 1)];
        let row = &raw[y * (stride + 1) + 1..(y + 1) * (stride + 1)];
        for x in 0..stride {
            let left = if x >= channels { pixels[y * stride + x - channels] } else { 0 };
            let up = if y > 0 { pixels[(y - 1) * stride + x] } else { 0 };
            let up_left = if y > 0 && x >= channels {
                pixels[(y - 1) * stride + x - channels]
            } else {
                0
            };
            let v = match filter {
                0 => row[x],
                1 => row[x].wrapping_add(left),
                2 => row[x].wrapping_add(up),
                3 => row[x].wrapping_add(((left as u16 + up as u16) / 2) as u8),
                4 => row[x].wrapping_add(paeth(left as i32, up as i32, up_left as i32)),
                _ => return Err(format!("unknown PNG scanline filter {filter}")),
            };
            pixels[y * stride + x] = v;
        }
    }
    let mut rgb = vec![0u8; width as usize * height as usize * 3];
    for i in 0..(width as usize * height as usize) {
        let p = &pixels[i * channels..(i + 1) * channels];
        rgb[i * 3] = p[0];
        rgb[i * 3 + 1] = if channels >= 3 { p[1] } else { p[0] };
        rgb[i * 3 + 2] = if channels >= 3 { p[2] } else { p[0] };
    }
    Ok(Image { width, height, rgb })
}

// ---- redact --------------------------------------------------------------

/// Pixelate the rectangle (clamped to the image) into `block`-sized
/// average blocks. Returns the clamped rectangle actually covered.
pub fn pixelate(img: &mut Image, x: u32, y: u32, w: u32, h: u32, block: u32) -> Option<(u32, u32, u32, u32)> {
    let x0 = x.min(img.width);
    let y0 = y.min(img.height);
    let x1 = x.saturating_add(w).min(img.width);
    let y1 = y.saturating_add(h).min(img.height);
    if x0 >= x1 || y0 >= y1 {
        return None;
    }
    let block = block.max(2);
    let stride = img.width as usize * 3;
    let mut by = y0;
    while by < y1 {
        let mut bx = x0;
        while bx < x1 {
            let ex = (bx + block).min(x1);
            let ey = (by + block).min(y1);
            let mut sum = [0u64; 3];
            let mut n = 0u64;
            for yy in by..ey {
                for xx in bx..ex {
                    let i = yy as usize * stride + xx as usize * 3;
                    for c in 0..3 {
                        sum[c] += img.rgb[i + c] as u64;
                    }
                    n += 1;
                }
            }
            let avg = [(sum[0] / n) as u8, (sum[1] / n) as u8, (sum[2] / n) as u8];
            for yy in by..ey {
                for xx in bx..ex {
                    let i = yy as usize * stride + xx as usize * 3;
                    img.rgb[i..i + 3].copy_from_slice(&avg);
                }
            }
            bx = ex;
        }
        by = (by + block).min(y1);
        if by >= y1 {
            break;
        }
    }
    Some((x0, y0, x1 - x0, y1 - y0))
}

pub fn parse_region(s: &str) -> Result<(u32, u32, u32, u32), String> {
    let parts: Vec<&str> = s.split(',').collect();
    if parts.len() != 4 {
        return Err(format!("region must be x,y,w,h (got {s:?})"));
    }
    let mut v = [0u32; 4];
    for (i, p) in parts.iter().enumerate() {
        v[i] = p
            .trim()
            .parse()
            .map_err(|_| format!("region must be x,y,w,h numbers (got {s:?})"))?;
    }
    if v[2] == 0 || v[3] == 0 {
        return Err("region width and height must be at least 1".into());
    }
    Ok((v[0], v[1], v[2], v[3]))
}

pub fn default_redacted_out(input: &Path) -> PathBuf {
    let stem = input.file_stem().and_then(|s| s.to_str()).unwrap_or("shot");
    input.with_file_name(format!("{stem}-redacted.png"))
}

/// Window redact: every box must be non-empty and wholly inside the image.
/// A partly outside box is refused before anything is written.
pub fn validate_boxes(img: &Image, boxes: &[(u32, u32, u32, u32)]) -> Result<(), String> {
    if boxes.is_empty() {
        return Err("redact needs at least one box".into());
    }
    for (i, &(x, y, w, h)) in boxes.iter().enumerate() {
        if w == 0 || h == 0 {
            return Err(format!(
                "box {} is empty (width and height must be at least 1)",
                i + 1
            ));
        }
        if x >= img.width || y >= img.height
            || x.saturating_add(w) > img.width
            || y.saturating_add(h) > img.height
        {
            return Err(format!(
                "box {} ({x},{y},{w},{h}) is outside the {}x{} image",
                i + 1, img.width, img.height
            ));
        }
    }
    Ok(())
}

/// Redact several boxes in one pass into `out`, never touching `input`.
pub fn redact_boxes(input: &Path, boxes: &[(u32, u32, u32, u32)], out: &Path) -> Result<(), String> {
    let same = match (fs::canonicalize(input), fs::canonicalize(out)) {
        (Ok(a), Ok(b)) => a == b,
        _ => input == out,
    };
    if same {
        return Err("refusing to overwrite the original; pick a different output".into());
    }
    let mut img = read_png(input)?;
    validate_boxes(&img, boxes)?;
    for &(x, y, w, h) in boxes {
        pixelate(&mut img, x, y, w, h, 12);
    }
    if let Some(parent) = out.parent() {
        let _ = fs::create_dir_all(parent);
    }
    png::write_png(out, img.width, img.height, &img.rgb)
        .map_err(|e| format!("cannot write {}: {e}", out.display()))
}

/// `flarium-shot redact <in.png> <x,y,w,h> [out.png]`
pub fn cmd_redact(input: &Path, region: &str, out: Option<PathBuf>) -> i32 {
    let (x, y, w, h) = match parse_region(region) {
        Ok(r) => r,
        Err(e) => {
            eprintln!("flarium-shot: {e}");
            return 2;
        }
    };
    let out = out.unwrap_or_else(|| default_redacted_out(input));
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
    match pixelate(&mut img, x, y, w, h, 12) {
        Some((cx, cy, cw, ch)) => {
            if let Some(parent) = out.parent() {
                let _ = fs::create_dir_all(parent);
            }
            match png::write_png(&out, img.width, img.height, &img.rgb) {
                Ok(()) => {
                    println!(
                        "redacted {cx},{cy},{cw},{ch} -> {} (original untouched)",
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
        None => {
            eprintln!(
                "flarium-shot: region {region} does not overlap the {}x{} image",
                img.width, img.height
            );
            2
        }
    }
}
