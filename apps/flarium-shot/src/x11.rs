//! X11 screenshot capture over the X11 wire protocol, std-only Rust.
//! Connects to the local X server socket, reads _NET_ACTIVE_WINDOW, and uses
//! GetImage on the root window (full screen, window rect, or region).

use std::env;
use std::fs;
use std::io::{Read, Write};
use std::os::unix::net::UnixStream;
use std::path::Path;

const X_GET_GEOMETRY: u8 = 14;
const X_INTERN_ATOM: u8 = 16;
const X_GET_PROPERTY: u8 = 20;
const X_GRAB_POINTER: u8 = 26;
const X_UNGRAB_POINTER: u8 = 27;
const X_QUERY_POINTER: u8 = 38;
const X_TRANSLATE_COORDS: u8 = 40;
const X_GET_IMAGE: u8 = 73;

const BUTTON_PRESS: u8 = 4;
const BUTTON_RELEASE: u8 = 5;

struct Cursor<'a> {
    b: &'a [u8],
    p: usize,
}

impl<'a> Cursor<'a> {
    fn new(b: &'a [u8]) -> Self {
        Cursor { b, p: 0 }
    }
    fn take(&mut self, n: usize) -> Result<&'a [u8], String> {
        if self.p + n > self.b.len() {
            return Err("X11 reply is shorter than expected".into());
        }
        let s = &self.b[self.p..self.p + n];
        self.p += n;
        Ok(s)
    }
    fn u8(&mut self) -> Result<u8, String> {
        Ok(self.take(1)?[0])
    }
    fn u16(&mut self) -> Result<u16, String> {
        let s = self.take(2)?;
        Ok(u16::from_le_bytes([s[0], s[1]]))
    }
    fn u32(&mut self) -> Result<u32, String> {
        let s = self.take(4)?;
        Ok(u32::from_le_bytes([s[0], s[1], s[2], s[3]]))
    }
    fn skip(&mut self, n: usize) -> Result<(), String> {
        self.take(n).map(|_| ())
    }
    fn pad4(&mut self) -> Result<(), String> {
        let rem = self.p % 4;
        if rem != 0 {
            self.skip(4 - rem)?;
        }
        Ok(())
    }
}

fn le_u16(b: &[u8], o: usize) -> u16 {
    u16::from_le_bytes([b[o], b[o + 1]])
}
fn le_i16(b: &[u8], o: usize) -> i16 {
    i16::from_le_bytes([b[o], b[o + 1]])
}
fn le_u32(b: &[u8], o: usize) -> u32 {
    u32::from_le_bytes([b[o], b[o + 1], b[o + 2], b[o + 3]])
}

pub struct Image {
    pub width: u32,
    pub height: u32,
    pub rgb: Vec<u8>,
}

struct Rect {
    x: i32,
    y: i32,
    w: u32,
    h: u32,
}

struct Geometry {
    x: i16,
    y: i16,
    width: u16,
    height: u16,
}

struct X11 {
    stream: UnixStream,
    root: u32,
    root_visual: u32,
    width: u16,
    height: u16,
    depth: u8,
    bits_per_pixel: u8,
    byte_order_lsb: bool,
    scanline_pad: u8,
    red_mask: u32,
    green_mask: u32,
    blue_mask: u32,
    pending: Vec<Vec<u8>>,
}

fn parse_display(display: &str) -> Result<(u32, String), String> {
    let colon = display
        .rfind(':')
        .ok_or_else(|| format!("invalid DISPLAY '{display}'"))?;
    let host = &display[..colon];
    let rest = &display[colon + 1..];
    let num: u32 = rest
        .split('.')
        .next()
        .unwrap_or("")
        .parse()
        .map_err(|_| format!("invalid DISPLAY '{display}'"))?;
    if !host.is_empty() && host != "unix" && host != "localhost" {
        return Err(format!(
            "X11 display '{display}' is remote; Flair Shot only captures a local X server"
        ));
    }
    Ok((num, format!("/tmp/.X11-unix/X{num}")))
}

fn hostname() -> String {
    fs::read_to_string("/proc/sys/kernel/hostname")
        .map(|s| s.trim().to_string())
        .unwrap_or_default()
}

fn xauth_cookie(display_num: u32) -> Option<(Vec<u8>, Vec<u8>)> {
    let path = match env::var("XAUTHORITY") {
        Ok(p) if !p.is_empty() => std::path::PathBuf::from(p),
        _ => {
            let home = env::var("HOME").unwrap_or_else(|_| "/tmp".into());
            std::path::PathBuf::from(home).join(".Xauthority")
        }
    };
    let data = fs::read(path).ok()?;
    let num = display_num.to_string();
    let host = hostname();
    let mut best: Option<(Vec<u8>, Vec<u8>)> = None;
    let mut p = 0usize;
    while p + 2 <= data.len() {
        let field = |p: &mut usize| -> Option<Vec<u8>> {
            if *p + 2 > data.len() {
                return None;
            }
            let len = u16::from_be_bytes([data[*p], data[*p + 1]]) as usize;
            *p += 2;
            if *p + len > data.len() {
                return None;
            }
            let v = data[*p..*p + len].to_vec();
            *p += len;
            Some(v)
        };
        let family = match field(&mut p) {
            Some(f) if f.len() == 2 => u16::from_be_bytes([f[0], f[1]]),
            _ => break,
        };
        let addr = match field(&mut p) {
            Some(v) => v,
            None => break,
        };
        let number = match field(&mut p) {
            Some(v) => v,
            None => break,
        };
        let name = match field(&mut p) {
            Some(v) => v,
            None => break,
        };
        let cookie = match field(&mut p) {
            Some(v) => v,
            None => break,
        };
        if name != b"MIT-MAGIC-COOKIE-1" {
            continue;
        }
        let num_ok = number == num.as_bytes() || number.is_empty();
        if !num_ok {
            continue;
        }
        let host_ok = family == 65535
            || (family == 256 && addr == host.as_bytes())
            || (family == 0 && (addr == b"127.0.0.1" || addr == b"localhost"));
        if host_ok {
            best = Some((name, cookie));
            break;
        }
        if best.is_none() {
            best = Some((name, cookie));
        }
    }
    best
}

impl X11 {
    fn connect() -> Result<X11, String> {
        let display = env::var("DISPLAY").map_err(|_| "DISPLAY is not set".to_string())?;
        let (num, socket_path) = parse_display(&display)?;
        let mut stream = UnixStream::connect(&socket_path)
            .map_err(|e| format!("cannot connect to X server {display} ({socket_path}): {e}"))?;

        let (auth_name, auth_data) = match xauth_cookie(num) {
            Some((n, d)) => (n, d),
            None => (Vec::new(), Vec::new()),
        };
        let mut req = Vec::new();
        req.push(0x6c); // LSBFirst
        req.push(0);
        req.extend_from_slice(&11u16.to_le_bytes());
        req.extend_from_slice(&0u16.to_le_bytes());
        req.extend_from_slice(&(auth_name.len() as u16).to_le_bytes());
        req.extend_from_slice(&(auth_data.len() as u16).to_le_bytes());
        req.extend_from_slice(&[0, 0]);
        req.extend_from_slice(&auth_name);
        while req.len() % 4 != 0 {
            req.push(0);
        }
        req.extend_from_slice(&auth_data);
        while req.len() % 4 != 0 {
            req.push(0);
        }
        stream
            .write_all(&req)
            .map_err(|e| format!("X11 setup write failed: {e}"))?;

        let mut head = [0u8; 8];
        stream
            .read_exact(&mut head)
            .map_err(|e| format!("X11 setup read failed: {e}"))?;
        let status = head[0];
        let reason_len = head[1] as usize;
        let extra_len = u16::from_le_bytes([head[6], head[7]]) as usize * 4;
        let mut extra = vec![0u8; extra_len];
        stream
            .read_exact(&mut extra)
            .map_err(|e| format!("X11 setup parse failed: {e}"))?;
        if status != 1 {
            let reason = String::from_utf8_lossy(&extra[..reason_len.min(extra.len())]).to_string();
            return Err(format!("X server refused connection: {reason}"));
        }

        let mut c = Cursor::new(&extra);
        let _release = c.u32()?;
        let _rid_base = c.u32()?;
        let _rid_mask = c.u32()?;
        let _motion_buf = c.u32()?;
        let vendor_len = c.u16()? as usize;
        let _max_req = c.u16()?;
        let num_screens = c.u8()?;
        let num_formats = c.u8()?;
        let image_byte_order = c.u8()?;
        let _bitmap_bit_order = c.u8()?;
        let _scanline_unit = c.u8()?;
        let _bitmap_scanline_pad = c.u8()?;
        let _min_keycode = c.u8()?;
        let _max_keycode = c.u8()?;
        let _pad = c.u32()?;
        c.skip(vendor_len)?;
        c.pad4()?;

        let mut formats: Vec<(u8, u8, u8)> = Vec::new();
        for _ in 0..num_formats {
            let d = c.u8()?;
            let bpp = c.u8()?;
            let sp = c.u8()?;
            c.skip(5)?;
            formats.push((d, bpp, sp));
        }

        let mut root = 0u32;
        let mut root_visual = 0u32;
        let mut width = 0u16;
        let mut height = 0u16;
        let mut depth = 0u8;
        let mut red_mask = 0u32;
        let mut green_mask = 0u32;
        let mut blue_mask = 0u32;
        for s in 0..num_screens {
            let s_root = c.u32()?;
            let _cmap = c.u32()?;
            let _white = c.u32()?;
            let _black = c.u32()?;
            let _input = c.u32()?;
            let s_w = c.u16()?;
            let s_h = c.u16()?;
            let _wmm = c.u16()?;
            let _hmm = c.u16()?;
            let _minmap = c.u16()?;
            let _maxmap = c.u16()?;
            let s_visual = c.u32()?;
            let _backing = c.u8()?;
            let _save = c.u8()?;
            let s_depth = c.u8()?;
            let num_depths = c.u8()?;
            let mut masks = None;
            for _ in 0..num_depths {
                let d = c.u8()?;
                c.skip(1)?;
                let n_visuals = c.u16()?;
                c.skip(4)?;
                for _ in 0..n_visuals {
                    let vid = c.u32()?;
                    let _class = c.u8()?;
                    let _bits_rgb = c.u8()?;
                    let _entries = c.u16()?;
                    let rm = c.u32()?;
                    let gm = c.u32()?;
                    let bm = c.u32()?;
                    c.skip(4)?;
                    if vid == s_visual {
                        masks = Some((rm, gm, bm));
                    }
                    let _ = d;
                }
            }
            if s == 0 {
                root = s_root;
                root_visual = s_visual;
                width = s_w;
                height = s_h;
                depth = s_depth;
                if let Some((rm, gm, bm)) = masks {
                    red_mask = rm;
                    green_mask = gm;
                    blue_mask = bm;
                }
            }
        }
        if root == 0 || width == 0 || height == 0 {
            return Err("X server reported no usable screen".into());
        }
        if red_mask == 0 && green_mask == 0 && blue_mask == 0 {
            // TrueColor fallback for the common 24-bit layout.
            if depth == 24 || depth == 32 {
                red_mask = 0xff0000;
                green_mask = 0x00ff00;
                blue_mask = 0x0000ff;
            }
        }
        let (bits_per_pixel, scanline_pad) = formats
            .iter()
            .find(|(d, _, _)| *d == depth)
            .map(|(_, bpp, sp)| (*bpp, *sp))
            .unwrap_or((32, 32));

        Ok(X11 {
            stream,
            root,
            root_visual,
            width,
            height,
            depth,
            bits_per_pixel,
            byte_order_lsb: image_byte_order == 0,
            scanline_pad,
            red_mask,
            green_mask,
            blue_mask,
            pending: Vec::new(),
        })
    }

    fn send_request(&mut self, opcode: u8, data: u8, body: &[u8]) -> Result<(), String> {
        let total = 4 + body.len();
        if total % 4 != 0 {
            return Err("internal X11 request is not 4-byte aligned".into());
        }
        let mut req = Vec::with_capacity(total);
        req.push(opcode);
        req.push(data);
        req.extend_from_slice(&((total / 4) as u16).to_le_bytes());
        req.extend_from_slice(body);
        self.stream
            .write_all(&req)
            .map_err(|e| format!("X11 request write failed: {e}"))
    }

    fn read_raw_packet(&mut self) -> Result<Vec<u8>, String> {
        let mut head = [0u8; 32];
        self.stream
            .read_exact(&mut head)
            .map_err(|e| format!("X11 reply read failed: {e}"))?;
        match head[0] {
            0 => {
                let code = head[1];
                let bad = le_u32(&head, 4);
                let minor = le_u16(&head, 8);
                let major = head[10];
                Err(format!(
                    "X11 error {code} (request {major}.{minor}, resource {bad:#x})"
                ))
            }
            1 => {
                let extra = le_u32(&head, 4) as usize * 4;
                let mut v = head.to_vec();
                if extra > 0 {
                    let start = v.len();
                    v.resize(start + extra, 0);
                    self.stream
                        .read_exact(&mut v[start..])
                        .map_err(|e| format!("X11 reply body read failed: {e}"))?;
                }
                Ok(v)
            }
            _ => Ok(head.to_vec()),
        }
    }

    fn next_packet(&mut self) -> Result<Vec<u8>, String> {
        if !self.pending.is_empty() {
            return Ok(self.pending.remove(0));
        }
        self.read_raw_packet()
    }

    fn request_reply(&mut self, opcode: u8, data: u8, body: &[u8]) -> Result<Vec<u8>, String> {
        self.send_request(opcode, data, body)?;
        loop {
            let pkt = self.read_raw_packet()?;
            if pkt[0] == 1 || pkt[0] == 0 {
                return Ok(pkt);
            }
            self.pending.push(pkt);
        }
    }

    fn next_event(&mut self) -> Result<Vec<u8>, String> {
        loop {
            let pkt = self.next_packet()?;
            if pkt[0] >= 2 {
                return Ok(pkt);
            }
            if pkt[0] == 0 {
                return Err("X11 error while waiting for input".into());
            }
            // Unexpected reply; keep reading.
        }
    }

    fn intern_atom(&mut self, name: &str) -> Result<u32, String> {
        let mut body = Vec::new();
        body.extend_from_slice(&(name.len() as u16).to_le_bytes());
        body.extend_from_slice(&[0, 0]);
        body.extend_from_slice(name.as_bytes());
        while body.len() % 4 != 0 {
            body.push(0);
        }
        let reply = self.request_reply(X_INTERN_ATOM, 0, &body)?;
        if reply.len() < 12 {
            return Err("short InternAtom reply".into());
        }
        Ok(le_u32(&reply, 8))
    }

    fn active_window(&mut self) -> Result<Option<u32>, String> {
        let atom = self.intern_atom("_NET_ACTIVE_WINDOW")?;
        let mut body = Vec::new();
        body.extend_from_slice(&self.root.to_le_bytes());
        body.extend_from_slice(&atom.to_le_bytes());
        body.extend_from_slice(&0u32.to_le_bytes()); // any property type
        body.extend_from_slice(&0u32.to_le_bytes()); // long offset
        body.extend_from_slice(&1u32.to_le_bytes()); // long length
        let reply = self.request_reply(X_GET_PROPERTY, 0 /* delete = false */, &body)?;
        if reply.len() < 32 {
            return Err("short GetProperty reply".into());
        }
        let format = reply[1];
        let n_items = le_u32(&reply, 16);
        if format == 32 && n_items >= 1 && reply.len() >= 36 {
            let win = le_u32(&reply, 32);
            if win != 0 && win != self.root {
                return Ok(Some(win));
            }
        }
        Ok(None)
    }

    fn get_geometry(&mut self, drawable: u32) -> Result<Geometry, String> {
        let body = drawable.to_le_bytes();
        let reply = self.request_reply(X_GET_GEOMETRY, 0, &body)?;
        if reply.len() < 24 {
            return Err("short GetGeometry reply".into());
        }
        Ok(Geometry {
            x: le_i16(&reply, 12),
            y: le_i16(&reply, 14),
            width: le_u16(&reply, 16),
            height: le_u16(&reply, 18),
        })
    }

    fn translate_coords(&mut self, src: u32, dst: u32) -> Result<(i16, i16), String> {
        let mut body = Vec::new();
        body.extend_from_slice(&src.to_le_bytes());
        body.extend_from_slice(&dst.to_le_bytes());
        body.extend_from_slice(&0i16.to_le_bytes());
        body.extend_from_slice(&0i16.to_le_bytes());
        let reply = self.request_reply(X_TRANSLATE_COORDS, 0, &body)?;
        if reply.len() < 16 {
            return Err("short TranslateCoords reply".into());
        }
        Ok((le_i16(&reply, 12), le_i16(&reply, 14)))
    }

    fn query_pointer(&mut self) -> Result<(i16, i16, u32), String> {
        let body = self.root.to_le_bytes();
        let reply = self.request_reply(X_QUERY_POINTER, 0, &body)?;
        if reply.len() < 22 {
            return Err("short QueryPointer reply".into());
        }
        Ok((
            le_i16(&reply, 12),
            le_i16(&reply, 14),
            le_u32(&reply, 8),
        ))
    }

    fn grab_pointer(&mut self) -> Result<(), String> {
        let mut body = Vec::new();
        body.extend_from_slice(&self.root.to_le_bytes());
        let mask: u16 = (1 << 2) | (1 << 3); // ButtonPressMask | ButtonReleaseMask
        body.extend_from_slice(&mask.to_le_bytes());
        body.push(1); // Async
        body.push(1); // Async
        body.extend_from_slice(&0u32.to_le_bytes()); // confine_to None
        body.extend_from_slice(&0u32.to_le_bytes()); // cursor None
        body.extend_from_slice(&0u32.to_le_bytes()); // time CurrentTime
        let reply = self.request_reply(X_GRAB_POINTER, 0, &body)?;
        if reply.len() < 2 || reply[1] != 0 {
            return Err("cannot grab the pointer on the X display".into());
        }
        Ok(())
    }

    fn ungrab_pointer(&mut self) -> Result<(), String> {
        let body = 0u32.to_le_bytes();
        self.send_request(X_UNGRAB_POINTER, 0, &body)
    }

    fn pick_window(&mut self) -> Result<u32, String> {
        self.grab_pointer()?;
        let mut press = None;
        while press.is_none() {
            let pkt = self.next_event()?;
            if pkt[0] == BUTTON_PRESS {
                press = Some((le_i16(&pkt, 20), le_i16(&pkt, 22)));
            }
        }
        let (_, _, child) = self.query_pointer()?;
        let _ = self.ungrab_pointer();
        if child != 0 {
            Ok(child)
        } else {
            Err("no window under the pointer".into())
        }
    }

    fn pick_region(&mut self) -> Result<Rect, String> {
        self.grab_pointer()?;
        let mut start: Option<(i16, i16)> = None;
        let end;
        loop {
            let pkt = self.next_event()?;
            if pkt[0] == BUTTON_PRESS && start.is_none() {
                start = Some((le_i16(&pkt, 20), le_i16(&pkt, 22)));
            } else if pkt[0] == BUTTON_RELEASE {
                if start.is_some() {
                    end = (le_i16(&pkt, 20), le_i16(&pkt, 22));
                    break;
                }
            }
        }
        let _ = self.ungrab_pointer();
        let (x1, y1) = start.ok_or_else(|| "region selection was cancelled".to_string())?;
        let (x2, y2) = end;
        let x = x1.min(x2) as i32;
        let y = y1.min(y2) as i32;
        let w = (x2 as i32 - x1 as i32).abs() + 1;
        let h = (y2 as i32 - y1 as i32).abs() + 1;
        Ok(Rect {
            x,
            y,
            w: w as u32,
            h: h as u32,
        })
    }

    fn component(pixel: u32, mask: u32) -> u8 {
        if mask == 0 {
            return 0;
        }
        let shift = mask.trailing_zeros();
        let value = (pixel & mask) >> shift;
        let bits = (mask >> shift).count_ones();
        if bits >= 8 {
            (value >> (bits - 8)) as u8
        } else {
            ((value << (8 - bits)) & 0xff) as u8
        }
    }

    fn get_image(&mut self, drawable: u32, rect: &Rect) -> Result<Image, String> {
        let mut body = Vec::new();
        body.extend_from_slice(&drawable.to_le_bytes());
        body.extend_from_slice(&(rect.x as i16).to_le_bytes());
        body.extend_from_slice(&(rect.y as i16).to_le_bytes());
        body.extend_from_slice(&(rect.w as u16).to_le_bytes());
        body.extend_from_slice(&(rect.h as u16).to_le_bytes());
        body.extend_from_slice(&0xffff_ffffu32.to_le_bytes());
        let reply = self.request_reply(X_GET_IMAGE, 2, &body)?;
        if reply.len() < 32 {
            return Err("short GetImage reply".into());
        }
        let data = &reply[32..];
        let w = rect.w as usize;
        let h = rect.h as usize;
        let bpp = self.bits_per_pixel as usize;
        let pad_bits = self.scanline_pad.max(8) as usize;
        let stride_bits = w * bpp;
        let stride = (stride_bits + pad_bits - 1) / pad_bits * (pad_bits / 8);
        if data.len() < stride * h {
            return Err(format!(
                "GetImage returned {} bytes, expected at least {} ({}x{}, {} bpp)",
                data.len(),
                stride * h,
                w,
                h,
                bpp
            ));
        }
        let bytes_per_pixel = bpp / 8;
        if bytes_per_pixel == 0 || bytes_per_pixel > 4 {
            return Err(format!("unsupported X11 pixel size: {bpp} bits"));
        }
        let mut rgb = Vec::with_capacity(w * h * 3);
        for y in 0..h {
            let row = &data[y * stride..y * stride + stride];
            for x in 0..w {
                let px = &row[x * bytes_per_pixel..(x + 1) * bytes_per_pixel];
                let pixel = match bytes_per_pixel {
                    1 => px[0] as u32,
                    2 => u16::from_le_bytes([px[0], px[1]]) as u32,
                    3 => u32::from_le_bytes([px[0], px[1], px[2], 0]),
                    _ => {
                        if self.byte_order_lsb {
                            u32::from_le_bytes([px[0], px[1], px[2], px[3]])
                        } else {
                            u32::from_be_bytes([px[0], px[1], px[2], px[3]])
                        }
                    }
                };
                rgb.push(Self::component(pixel, self.red_mask));
                rgb.push(Self::component(pixel, self.green_mask));
                rgb.push(Self::component(pixel, self.blue_mask));
            }
        }
        let _ = self.depth;
        let _ = self.root_visual;
        Ok(Image {
            width: w as u32,
            height: h as u32,
            rgb,
        })
    }

    fn clamp_rect(&self, r: Rect) -> Result<Rect, String> {
        let x0 = r.x.max(0).min(self.width as i32);
        let y0 = r.y.max(0).min(self.height as i32);
        let x1 = (r.x + r.w as i32).max(0).min(self.width as i32);
        let y1 = (r.y + r.h as i32).max(0).min(self.height as i32);
        if x1 <= x0 || y1 <= y0 {
            return Err("capture area is outside the X screen".into());
        }
        Ok(Rect {
            x: x0,
            y: y0,
            w: (x1 - x0) as u32,
            h: (y1 - y0) as u32,
        })
    }
}

fn parse_region_env() -> Option<Result<Rect, String>> {
    let raw = env::var("FLARIUM_SHOT_REGION").ok()?;
    let nums = raw
        .split(|c: char| c == ',' || c.is_whitespace())
        .filter(|s| !s.is_empty())
        .map(|s| s.parse::<i32>())
        .collect::<Result<Vec<_>, _>>()
        .map_err(|_| format!("invalid FLARIUM_SHOT_REGION '{raw}' (expected x,y,w,h)"))
        .and_then(|v| {
            if v.len() == 4 {
                Ok(v)
            } else {
                Err(format!("invalid FLARIUM_SHOT_REGION '{raw}' (expected x,y,w,h)"))
            }
        });
    Some(nums.map(|v| Rect {
        x: v[0],
        y: v[1],
        w: v[2].max(0) as u32,
        h: v[3].max(0) as u32,
    }))
}

fn save_image(out: &Path, img: &Image) -> Result<(), String> {
    crate::png::write_png(out, img.width, img.height, &img.rgb)
        .map_err(|e| format!("cannot write {}: {e}", out.display()))
}

pub fn capture_full(out: &Path) -> Result<(), String> {
    let mut x = X11::connect()?;
    let rect = Rect {
        x: 0,
        y: 0,
        w: x.width as u32,
        h: x.height as u32,
    };
    let img = x.get_image(x.root, &rect)?;
    save_image(out, &img)
}

pub fn capture_region(out: &Path) -> Result<(), String> {
    let mut x = X11::connect()?;
    let rect = match parse_region_env() {
        Some(r) => r?,
        None => {
            eprintln!("flarium-shot: drag on the screen to select a region");
            x.pick_region()?
        }
    };
    let rect = x.clamp_rect(rect)?;
    let img = x.get_image(x.root, &rect)?;
    save_image(out, &img)
}

pub fn capture_window(out: &Path) -> Result<(), String> {
    let mut x = X11::connect()?;
    let win = match x.active_window()? {
        Some(w) => w,
        None => {
            eprintln!("flarium-shot: click the window to capture");
            x.pick_window()?
        }
    };
    let geom = x.get_geometry(win)?;
    let (tx, ty) = x.translate_coords(win, x.root)?;
    let rect = x.clamp_rect(Rect {
        x: tx as i32,
        y: ty as i32,
        w: geom.width as u32,
        h: geom.height as u32,
    })?;
    let _ = (geom.x, geom.y);
    let img = x.get_image(x.root, &rect)?;
    save_image(out, &img)
}
