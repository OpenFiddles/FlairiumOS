//! Shot clean: strip metadata chunks from a PNG before sharing it.
//! Text/EXIF/time chunks can carry file paths, software names, or
//! timestamps the pixels never show. Only chunks needed to render the
//! same picture are kept; the original is never touched and removed
//! contents are never echoed back.

use std::collections::BTreeMap;
use std::fs;
use std::io::{Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};

use crate::png::crc32;

const SIGNATURE: &[u8; 8] = b"\x89PNG\r\n\x1a\n";
/// Chunks that change how the picture renders (plus APNG animation).
const KEEP: &[&[u8; 4]] = &[
    b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM",
    b"sRGB", b"iCCP", b"sBIT", b"bKGD", b"hIST", b"acTL", b"fcTL",
    b"fdAT",
];

pub struct Cleaned {
    pub bytes: Vec<u8>,
    /// Removed chunk kind -> count. Kinds only, never contents.
    pub removed: BTreeMap<String, usize>,
    pub removed_bytes: usize,
}

pub fn clean_png(data: &[u8]) -> Result<Cleaned, String> {
    if data.len() < 8 || &data[..8] != SIGNATURE {
        return Err("not a PNG file".into());
    }
    let mut out = SIGNATURE.to_vec();
    let mut removed: BTreeMap<String, usize> = BTreeMap::new();
    let mut removed_bytes = 0usize;
    let (mut seen_ihdr, mut seen_idat, mut seen_iend) = (false, false, false);
    let mut pos = 8usize;
    while pos < data.len() {
        if seen_iend {
            return Err("trailing data after IEND; refusing to guess".into());
        }
        if pos + 12 > data.len() {
            return Err("truncated PNG chunk".into());
        }
        let len = u32::from_be_bytes(data[pos..pos + 4].try_into().unwrap()) as usize;
        let kind: &[u8; 4] = data[pos + 4..pos + 8].try_into().unwrap();
        let end = pos + 12 + len;
        if end > data.len() {
            return Err("truncated PNG chunk".into());
        }
        let body = &data[pos + 8..pos + 8 + len];
        let crc = u32::from_be_bytes(data[pos + 8 + len..end].try_into().unwrap());
        let mut crc_input = Vec::with_capacity(4 + len);
        crc_input.extend_from_slice(kind);
        crc_input.extend_from_slice(body);
        if crc32(&crc_input) != crc {
            return Err(format!(
                "corrupt PNG: {} chunk fails its checksum",
                String::from_utf8_lossy(kind)
            ));
        }
        if !seen_ihdr && kind != b"IHDR" {
            return Err("corrupt PNG: first chunk is not IHDR".into());
        }
        match kind {
            b"IHDR" => seen_ihdr = true,
            b"IDAT" => seen_idat = true,
            b"IEND" => seen_iend = true,
            _ => {}
        }
        if KEEP.contains(&kind) {
            out.extend_from_slice(&data[pos..end]);
        } else if kind[0].is_ascii_uppercase() {
            // Unknown critical chunk: dropping it could break the picture.
            return Err(format!(
                "unknown critical chunk {}; refusing to drop it",
                String::from_utf8_lossy(kind)
            ));
        } else {
            *removed.entry(String::from_utf8_lossy(kind).into_owned()).or_default() += 1;
            removed_bytes += end - pos;
        }
        pos = end;
    }
    if !seen_ihdr || !seen_idat || !seen_iend {
        return Err("incomplete PNG (needs IHDR, IDAT and IEND)".into());
    }
    Ok(Cleaned { bytes: out, removed, removed_bytes })
}

/// Filmstrip hint: how many metadata chunks CLEAN would strip, counted
/// by walking chunk headers only (bodies are skipped with seek, never
/// read, so contents cannot leak and big shots stay cheap). `None`
/// means unknown: unreadable, not a PNG, truncated, trailing data, or
/// an unknown critical chunk clean would refuse. Checksums are not
/// verified here -- CLEAN itself still verifies before writing.
pub fn metadata_hint(path: &Path) -> Option<usize> {
    let mut f = fs::File::open(path).ok()?;
    let file_len = f.metadata().ok()?.len();
    let mut sig = [0u8; 8];
    f.read_exact(&mut sig).ok()?;
    if &sig != SIGNATURE {
        return None;
    }
    let (mut seen_ihdr, mut seen_idat, mut seen_iend) = (false, false, false);
    let mut count = 0usize;
    let mut pos = 8u64;
    while pos < file_len {
        if seen_iend || pos + 12 > file_len {
            return None;
        }
        f.seek(SeekFrom::Start(pos)).ok()?;
        let mut head = [0u8; 8];
        f.read_exact(&mut head).ok()?;
        let len = u32::from_be_bytes(head[..4].try_into().unwrap()) as u64;
        let kind: &[u8; 4] = head[4..8].try_into().unwrap();
        let end = pos.checked_add(12)?.checked_add(len)?;
        if end > file_len {
            return None;
        }
        if !seen_ihdr && kind != b"IHDR" {
            return None;
        }
        match kind {
            b"IHDR" => seen_ihdr = true,
            b"IDAT" => seen_idat = true,
            b"IEND" => seen_iend = true,
            _ => {}
        }
        if KEEP.contains(&kind) {
            // Rendering chunk: kept, not counted.
        } else if kind[0].is_ascii_uppercase() {
            return None;
        } else {
            count += 1;
        }
        pos = end;
    }
    if seen_ihdr && seen_idat && seen_iend {
        Some(count)
    } else {
        None
    }
}

pub fn default_clean_out(input: &Path) -> PathBuf {
    let stem = input.file_stem().and_then(|s| s.to_str()).unwrap_or("shot");
    input.with_file_name(format!("{stem}-clean.png"))
}

pub struct CleanDone {
    pub out: PathBuf,
    pub removed: BTreeMap<String, usize>,
    pub removed_bytes: usize,
}

/// Window path: clean into the default `-clean.png` beside the shot,
/// same rules as the CLI. The original is never written.
pub fn clean_to_default(input: &Path) -> Result<CleanDone, String> {
    let out = default_clean_out(input);
    let data = fs::read(input)
        .map_err(|e| format!("cannot read {}: {e}", input.display()))?;
    let cleaned = clean_png(&data)?;
    if let Some(parent) = out.parent() {
        let _ = fs::create_dir_all(parent);
    }
    fs::write(&out, &cleaned.bytes)
        .map_err(|e| format!("cannot write {}: {e}", out.display()))?;
    Ok(CleanDone { out, removed: cleaned.removed, removed_bytes: cleaned.removed_bytes })
}

/// `flarium-shot clean <in.png> [out.png] [--json]`
pub fn cmd_clean(args: &[String]) -> i32 {
    let mut json = false;
    let mut paths: Vec<&String> = Vec::new();
    for a in args {
        if a == "--json" {
            json = true;
        } else if a.starts_with("--") {
            eprintln!("usage: flarium-shot clean <in.png> [out.png] [--json]");
            return 2;
        } else {
            paths.push(a);
        }
    }
    let (input, out) = match paths.as_slice() {
        [input] => (Path::new(input), default_clean_out(Path::new(input))),
        [input, out] => (Path::new(input), PathBuf::from(out)),
        _ => {
            eprintln!("usage: flarium-shot clean <in.png> [out.png] [--json]");
            return 2;
        }
    };
    let same = match (fs::canonicalize(input), fs::canonicalize(&out)) {
        (Ok(a), Ok(b)) => a == b,
        _ => input == out.as_path(),
    };
    if same {
        eprintln!("flarium-shot: refusing to overwrite the original; pick a different output");
        return 2;
    }
    let data = match fs::read(input) {
        Ok(d) => d,
        Err(e) => {
            eprintln!("flarium-shot: cannot read {}: {e}", input.display());
            return 1;
        }
    };
    let cleaned = match clean_png(&data) {
        Ok(c) => c,
        Err(e) => {
            eprintln!("flarium-shot: {e}");
            return 1;
        }
    };
    if let Some(parent) = out.parent() {
        let _ = fs::create_dir_all(parent);
    }
    if let Err(e) = fs::write(&out, &cleaned.bytes) {
        eprintln!("flarium-shot: cannot write {}: {e}", out.display());
        return 1;
    }
    let total: usize = cleaned.removed.values().sum();
    if json {
        let kinds: Vec<String> = cleaned
            .removed
            .iter()
            .map(|(k, n)| format!("\"{k}\":{n}"))
            .collect();
        println!(
            "{{\"out\":\"{}\",\"removedChunks\":{},\"removedBytes\":{},\"removed\":{{{}}},\"pixelsUnchanged\":true}}",
            out.display().to_string().replace('\\', "\\\\").replace('"', "\\\""),
            total,
            cleaned.removed_bytes,
            kinds.join(",")
        );
    } else if total == 0 {
        println!("already clean: no metadata chunks -> {} (original untouched)", out.display());
    } else {
        let kinds: Vec<String> =
            cleaned.removed.iter().map(|(k, n)| format!("{k} x{n}")).collect();
        println!(
            "cleaned {} metadata chunk{} ({}, {} bytes) -> {} (pixels unchanged, original untouched)",
            total,
            if total == 1 { "" } else { "s" },
            kinds.join(", "),
            cleaned.removed_bytes,
            out.display()
        );
    }
    0
}
