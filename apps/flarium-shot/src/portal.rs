//! Wayland capture through the desktop portal over D-Bus, std-only Rust.
//! Calls org.freedesktop.portal.Screenshot.Screenshot and copies the PNG the
//! portal returns to Shot's output path.

use std::env;
use std::fs;
use std::io::{Read, Write};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::net::UnixStream;
use std::path::Path;
use std::time::Duration;

const DEST_PORTAL: &str = "org.freedesktop.portal.Desktop";
const PATH_PORTAL: &str = "/org/freedesktop/portal/desktop";
const IFACE_SCREENSHOT: &str = "org.freedesktop.portal.Screenshot";
const IFACE_REQUEST: &str = "org.freedesktop.portal.Request";

fn align(v: &mut Vec<u8>, n: usize) {
    while v.len() % n != 0 {
        v.push(0);
    }
}

fn write_u32(v: &mut Vec<u8>, x: u32) {
    align(v, 4);
    v.extend_from_slice(&x.to_le_bytes());
}

fn write_string(v: &mut Vec<u8>, s: &str) {
    align(v, 4);
    v.extend_from_slice(&(s.len() as u32).to_le_bytes());
    v.extend_from_slice(s.as_bytes());
    v.push(0);
}

fn write_signature(v: &mut Vec<u8>, s: &str) {
    v.push(s.len() as u8);
    v.extend_from_slice(s.as_bytes());
    v.push(0);
}

fn write_variant_string(v: &mut Vec<u8>, s: &str) {
    write_signature(v, "s");
    write_string(v, s);
}

fn write_variant_bool(v: &mut Vec<u8>, b: bool) {
    write_signature(v, "b");
    write_u32(v, if b { 1 } else { 0 });
}

struct Msg {
    kind: u8,
    fields: Vec<(u8, String)>,
    body: Vec<u8>,
}

impl Msg {
    fn field(&self, code: u8) -> Option<&str> {
        self.fields
            .iter()
            .find(|(c, _)| *c == code)
            .map(|(_, s)| s.as_str())
    }
}

fn dbus_connect() -> Result<UnixStream, String> {
    let addr = env::var("DBUS_SESSION_BUS_ADDRESS")
        .map_err(|_| "DBUS_SESSION_BUS_ADDRESS is not set; cannot reach the screenshot portal".to_string())?;
    let mut stream = None;
    for part in addr.split(';') {
        let mut fields = part.split(',');
        let first = fields.next().unwrap_or("");
        let mut path: Option<String> = None;
        let mut abstract_name: Option<String> = None;
        let mut runtime = false;
        if first == "unix:path" {
            // handled below for key=value form
            continue;
        }
        if let Some(rest) = first.strip_prefix("unix:") {
            if let Some(p) = rest.strip_prefix("path=") {
                path = Some(p.to_string());
            } else if let Some(p) = rest.strip_prefix("abstract=") {
                abstract_name = Some(p.to_string());
            } else if rest == "runtime=yes" {
                runtime = true;
            }
        }
        for kv in fields {
            if let Some(p) = kv.strip_prefix("path=") {
                path = Some(p.to_string());
            } else if let Some(p) = kv.strip_prefix("abstract=") {
                abstract_name = Some(p.to_string());
            } else if kv == "runtime=yes" {
                runtime = true;
            }
        }
        if let Some(p) = path {
            if let Ok(s) = UnixStream::connect(&p) {
                stream = Some(s);
                break;
            }
        }
        if let Some(a) = abstract_name {
            let mut bytes = vec![0u8];
            bytes.extend_from_slice(a.as_bytes());
            let os = std::ffi::OsStr::from_bytes(&bytes);
            if let Ok(s) = UnixStream::connect(os) {
                stream = Some(s);
                break;
            }
        }
        if runtime {
            let dir = env::var("XDG_RUNTIME_DIR").unwrap_or_else(|_| "/run/user/1000".into());
            if let Ok(s) = UnixStream::connect(format!("{dir}/bus")) {
                stream = Some(s);
                break;
            }
        }
    }
    let mut stream = stream.ok_or_else(|| format!("cannot connect to session D-Bus at '{addr}'"))?;
    let _ = stream.set_read_timeout(Some(Duration::from_secs(180)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(30)));

    let uid = fs::read_to_string("/proc/self/status")
        .ok()
        .and_then(|s| {
            s.lines()
                .find(|l| l.starts_with("Uid:"))
                .and_then(|l| l.split_whitespace().nth(1).map(|v| v.to_string()))
        })
        .unwrap_or_else(|| "0".into());
    let hex: String = uid.bytes().map(|b| format!("{b:02x}")).collect();

    let mut req = vec![0u8];
    req.extend_from_slice(format!("AUTH EXTERNAL {hex}\r\n").as_bytes());
    stream
        .write_all(&req)
        .map_err(|e| format!("D-Bus auth write failed: {e}"))?;
    let mut line = Vec::new();
    let mut byte = [0u8; 1];
    loop {
        stream
            .read_exact(&mut byte)
            .map_err(|e| format!("D-Bus auth read failed: {e}"))?;
        line.push(byte[0]);
        if line.ends_with(b"\r\n") {
            break;
        }
        if line.len() > 1024 {
            return Err("D-Bus auth reply is too long".into());
        }
    }
    let line = String::from_utf8_lossy(&line).to_string();
    if !line.starts_with("OK") {
        return Err(format!("D-Bus authentication failed: {}", line.trim()));
    }
    stream
        .write_all(b"BEGIN\r\n")
        .map_err(|e| format!("D-Bus BEGIN write failed: {e}"))?;
    Ok(stream)
}

fn build_call(
    serial: u32,
    path: &str,
    iface: &str,
    member: &str,
    dest: &str,
    sig: &str,
    body: &[u8],
) -> Vec<u8> {
    let mut fields = Vec::new();
    // PATH = 1
    align(&mut fields, 8);
    fields.push(1);
    write_signature(&mut fields, "o");
    write_string(&mut fields, path);
    // INTERFACE = 2
    align(&mut fields, 8);
    fields.push(2);
    write_variant_string(&mut fields, iface);
    // MEMBER = 3
    align(&mut fields, 8);
    fields.push(3);
    write_variant_string(&mut fields, member);
    // DESTINATION = 6
    align(&mut fields, 8);
    fields.push(6);
    write_variant_string(&mut fields, dest);
    // SIGNATURE = 8
    align(&mut fields, 8);
    fields.push(8);
    write_signature(&mut fields, "g");
    write_signature(&mut fields, sig);

    let mut msg = Vec::new();
    msg.push(b'l');
    msg.push(1); // method call
    msg.push(0);
    msg.push(1);
    msg.extend_from_slice(&(body.len() as u32).to_le_bytes());
    msg.extend_from_slice(&serial.to_le_bytes());
    msg.extend_from_slice(&(fields.len() as u32).to_le_bytes());
    msg.extend_from_slice(&fields);
    while msg.len() % 8 != 0 {
        msg.push(0);
    }
    msg.extend_from_slice(body);
    msg
}

fn read_exact(stream: &mut UnixStream, n: usize) -> Result<Vec<u8>, String> {
    let mut v = vec![0u8; n];
    stream
        .read_exact(&mut v)
        .map_err(|e| format!("D-Bus read failed: {e}"))?;
    Ok(v)
}

struct R<'a> {
    b: &'a [u8],
    p: usize,
}
impl<'a> R<'a> {
    fn align(&mut self, n: usize) {
        while self.p % n != 0 {
            self.p += 1;
        }
    }
    fn u32(&mut self) -> Result<u32, String> {
        self.align(4);
        if self.p + 4 > self.b.len() {
            return Err("short D-Bus value".into());
        }
        let v = u32::from_le_bytes([self.b[self.p], self.b[self.p + 1], self.b[self.p + 2], self.b[self.p + 3]]);
        self.p += 4;
        Ok(v)
    }
    fn u8(&mut self) -> Result<u8, String> {
        if self.p + 1 > self.b.len() {
            return Err("short D-Bus value".into());
        }
        let v = self.b[self.p];
        self.p += 1;
        Ok(v)
    }
    fn string(&mut self) -> Result<String, String> {
        self.align(4);
        let len = self.u32()? as usize;
        if self.p + len + 1 > self.b.len() {
            return Err("short D-Bus string".into());
        }
        let s = String::from_utf8_lossy(&self.b[self.p..self.p + len]).to_string();
        self.p += len + 1;
        Ok(s)
    }
    fn signature(&mut self) -> Result<String, String> {
        let len = self.u8()? as usize;
        if self.p + len + 1 > self.b.len() {
            return Err("short D-Bus signature".into());
        }
        let s = String::from_utf8_lossy(&self.b[self.p..self.p + len]).to_string();
        self.p += len + 1;
        Ok(s)
    }
    fn skip_value(&mut self, sig: &str) -> Result<(), String> {
        match sig {
            "s" | "o" => {
                self.string()?;
            }
            "g" => {
                self.signature()?;
            }
            "u" | "b" | "i" | "h" => {
                self.u32()?;
            }
            _ => return Err(format!("unsupported D-Bus signature '{sig}'")),
        }
        Ok(())
    }
}

fn read_msg(stream: &mut UnixStream) -> Result<Msg, String> {
    let fixed = read_exact(stream, 16)?;
    if fixed[0] != b'l' {
        return Err("D-Bus message is not little-endian".into());
    }
    let kind = fixed[1];
    let body_len = u32::from_le_bytes([fixed[4], fixed[5], fixed[6], fixed[7]]) as usize;
    let fields_len = u32::from_le_bytes([fixed[12], fixed[13], fixed[14], fixed[15]]) as usize;
    if fields_len > 1_000_000 || body_len > 16_000_000 {
        return Err("D-Bus message is too large".into());
    }
    let fields_raw = read_exact(stream, fields_len)?;
    let pad = (8 - ((16 + fields_len) % 8)) % 8;
    if pad > 0 {
        read_exact(stream, pad)?;
    }
    let body = read_exact(stream, body_len)?;

    let mut fields = Vec::new();
    let mut r = R { b: &fields_raw, p: 0 };
    while r.p < fields_raw.len() {
        r.align(8);
        if r.p >= fields_raw.len() {
            break;
        }
        let code = r.u8()?;
        let sig = r.signature()?;
        match sig.as_str() {
            "s" | "o" => {
                let s = r.string()?;
                fields.push((code, s));
            }
            "g" => {
                let s = r.signature()?;
                fields.push((code, s));
            }
            "u" => {
                let v = r.u32()?;
                fields.push((code, v.to_string()));
            }
            _ => {
                r.skip_value(&sig)?;
            }
        }
        // Field struct ends with no padding; next field aligns to 8.
        r.align(8);
    }
    Ok(Msg { kind, fields, body })
}

fn reply_serial(msg: &Msg) -> Option<u32> {
    msg.field(5).and_then(|s| s.parse().ok())
}

fn parse_body_string(body: &[u8]) -> Result<String, String> {
    let mut r = R { b: body, p: 0 };
    r.string()
}

fn parse_response(body: &[u8]) -> Result<(u32, Option<String>), String> {
    let mut r = R { b: body, p: 0 };
    let response = r.u32()?;
    let array_len = r.u32()? as usize;
    r.align(8);
    let start = r.p;
    let end = (start + array_len).min(body.len());
    let mut uri = None;
    let mut p = start;
    while p + 8 <= end {
        let mut rr = R { b: body, p };
        rr.align(8);
        let key = match rr.string() {
            Ok(k) => k,
            Err(_) => break,
        };
        let sig = match rr.signature() {
            Ok(s) => s,
            Err(_) => break,
        };
        let value = match sig.as_str() {
            "s" => rr.string().ok(),
            _ => {
                let _ = rr.skip_value(&sig);
                None
            }
        };
        if key == "uri" {
            uri = value;
        }
        p = rr.p;
        if p <= start {
            break;
        }
    }
    Ok((response, uri))
}

fn percent_decode(s: &str) -> String {
    let b = s.as_bytes();
    let mut out = Vec::new();
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'%' && i + 2 < b.len() {
            let hex = std::str::from_utf8(&b[i + 1..i + 3]).ok();
            if let Some(v) = hex.and_then(|h| u8::from_str_radix(h, 16).ok()) {
                out.push(v);
                i += 3;
                continue;
            }
        }
        out.push(b[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).to_string()
}

fn uri_to_path(uri: &str) -> Result<String, String> {
    if let Some(rest) = uri.strip_prefix("file://") {
        if let Some(slash) = rest.find('/') {
            let host = &rest[..slash];
            if !host.is_empty() && host != "localhost" {
                return Err(format!("portal returned a remote URI: {uri}"));
            }
            return Ok(percent_decode(&rest[slash..]));
        }
    }
    if uri.starts_with('/') {
        return Ok(uri.to_string());
    }
    Err(format!("portal returned an unsupported URI: {uri}"))
}

pub fn capture(out: &Path, interactive: bool) -> Result<(), String> {
    let mut stream = dbus_connect()?;
    let mut serial: u32 = 1;

    // Hello: get our unique name.
    let hello = build_call(
        serial,
        "/org/freedesktop/DBus",
        "org.freedesktop.DBus",
        "Hello",
        "org.freedesktop.DBus",
        "",
        &[],
    );
    serial += 1;
    stream
        .write_all(&hello)
        .map_err(|e| format!("D-Bus Hello write failed: {e}"))?;
    let mut pending: Vec<Msg> = Vec::new();
    let unique;
    loop {
        let msg = read_msg(&mut stream)?;
        if msg.kind == 2 && reply_serial(&msg) == Some(1) {
            unique = parse_body_string(&msg.body)?;
            break;
        }
        if msg.kind == 3 {
            return Err(format!(
                "D-Bus Hello failed: {}",
                parse_body_string(&msg.body).unwrap_or_default()
            ));
        }
        pending.push(msg);
    }
    let sender = unique.trim_start_matches(':').replace('.', "_");

    // Subscribe to portal Response signals before calling Screenshot.
    let rule = format!(
        "type='signal',interface='{IFACE_REQUEST}',member='Response'"
    );
    let mut body = Vec::new();
    write_string(&mut body, &rule);
    let add_match = build_call(
        serial,
        "/org/freedesktop/DBus",
        "org.freedesktop.DBus",
        "AddMatch",
        "org.freedesktop.DBus",
        "s",
        &body,
    );
    let add_serial = serial;
    serial += 1;
    stream
        .write_all(&add_match)
        .map_err(|e| format!("D-Bus AddMatch write failed: {e}"))?;
    loop {
        let msg = read_msg(&mut stream)?;
        if msg.kind == 2 && reply_serial(&msg) == Some(add_serial) {
            break;
        }
        if msg.kind == 3 && reply_serial(&msg) == Some(add_serial) {
            return Err("D-Bus AddMatch failed".into());
        }
        pending.push(msg);
    }

    let token = format!("flariumshot{}", std::process::id());
    let predicted = format!(
        "/org/freedesktop/portal/desktop/request/{sender}/{token}"
    );

    // Screenshot(parent_window: s, options: a{sv})
    let mut call_body = Vec::new();
    write_string(&mut call_body, "");
    // a{sv}: handle_token, interactive
    let mut entries = Vec::new();
    align(&mut entries, 8);
    write_string(&mut entries, "handle_token");
    write_variant_string(&mut entries, &token);
    align(&mut entries, 8);
    write_string(&mut entries, "interactive");
    write_variant_bool(&mut entries, interactive);
    align(&mut call_body, 4);
    call_body.extend_from_slice(&(entries.len() as u32).to_le_bytes());
    align(&mut call_body, 8);
    call_body.extend_from_slice(&entries);

    let call = build_call(
        serial,
        PATH_PORTAL,
        IFACE_SCREENSHOT,
        "Screenshot",
        DEST_PORTAL,
        "sa{sv}",
        &call_body,
    );
    let call_serial = serial;
    stream
        .write_all(&call)
        .map_err(|e| format!("D-Bus Screenshot call write failed: {e}"))?;

    let mut early_responses: Vec<Msg> = Vec::new();
    let request_path;
    loop {
        let msg = match pending.is_empty() {
            true => read_msg(&mut stream)?,
            false => pending.remove(0),
        };
        if msg.kind == 2 && reply_serial(&msg) == Some(call_serial) {
            request_path = parse_body_string(&msg.body)?;
            break;
        }
        if msg.kind == 3 && reply_serial(&msg) == Some(call_serial) {
            return Err(format!(
                "screenshot portal refused the request: {}",
                parse_body_string(&msg.body).unwrap_or_default()
            ));
        }
        if msg.kind == 4
            && msg.field(3) == Some("Response")
            && msg.field(2) == Some(IFACE_REQUEST)
        {
            early_responses.push(msg);
        }
    }

    loop {
        let msg = match early_responses.is_empty() {
            true => read_msg(&mut stream)?,
            false => early_responses.remove(0),
        };
        if msg.kind != 4 {
            continue;
        }
        if msg.field(3) != Some("Response") || msg.field(2) != Some(IFACE_REQUEST) {
            continue;
        }
        if let Some(path) = msg.field(1) {
            if path != request_path {
                continue;
            }
        }
        let (response, uri) = parse_response(&msg.body)?;
        if response != 0 {
            return Err(match response {
                1 => "screenshot was cancelled".to_string(),
                2 => "screenshot portal returned an error".to_string(),
                other => format!("screenshot portal returned response {other}"),
            });
        }
        let uri = uri.ok_or_else(|| "screenshot portal returned no image URI".to_string())?;
        let src = uri_to_path(&uri)?;
        if let Some(parent) = out.parent() {
            fs::create_dir_all(parent)
                .map_err(|e| format!("cannot create {}: {e}", parent.display()))?;
        }
        fs::copy(&src, out)
            .map_err(|e| format!("cannot copy portal screenshot {src} to {}: {e}", out.display()))?;
        if Path::new(&src) != out {
            let _ = fs::remove_file(&src);
        }
        return Ok(());
    }
}
