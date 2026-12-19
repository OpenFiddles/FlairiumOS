//! flarium-window-proof -- open each Flair app through its real desktop entry
//! on the running Plasma session, find its real X11 window, and hold it on
//! screen while the host's QEMU screendump stage captures and judges pixels.
//!
//! Std-only Rust: no crates.io dependencies and no C source. The helper does
//! not paint anything and does not judge the screenshot; it only launches the
//! desktop entry, reports the X server's own window geometry on the serial
//! port, and checks that the window and process are still alive before closing
//! the app. The host smoke script takes the QEMU screendump and compares the
//! real framebuffer pixels.
use std::collections::HashSet;
use std::env;
use std::fs::{self, File, OpenOptions};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::os::unix::fs::OpenOptionsExt;
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

const APPS: [&str; 5] = [
    "flarium-notes",
    "flarium-store",
    "flarium-settings",
    "flarium-shot",
    "flarium-archive",
];
const STORE_BAD_PKG: &str = "no-such-package-flairium-63";
const STORE_AUTOTEST_DELAY_MS: &str = "9000";

extern "C" {
    fn kill(pid: i32, sig: i32) -> i32;
}
const SIGTERM: i32 = 15;
const SIGKILL: i32 = 9;

struct Sayer {
    serial: Option<File>,
}

impl Sayer {
    fn new() -> Sayer {
        let serial = OpenOptions::new()
            .create(true)
            .append(true)
            .open("/dev/ttyS0")
            .ok();
        Sayer { serial }
    }
    fn say(&mut self, line: &str) {
        println!("{line}");
        let _ = io::stdout().flush();
        if let Some(f) = &mut self.serial {
            let _ = writeln!(f, "{line}");
            let _ = f.flush();
        }
    }
}

struct TempFile(PathBuf);
impl Drop for TempFile {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.0);
    }
}

fn clean_text(s: &str) -> String {
    s.replace(['"', '\r', '\n'], " ")
}

#[derive(Clone)]
struct Desktop {
    path: PathBuf,
    name: String,
    exec: Vec<String>,
}

fn parse_desktop(path: &Path) -> Result<Desktop, String> {
    let text = fs::read_to_string(path).map_err(|e| format!("cannot read {}: {e}", path.display()))?;
    let mut in_entry = false;
    let mut name = String::new();
    let mut exec = String::new();
    for raw in text.lines() {
        let line = raw.trim();
        if line.starts_with('[') && line.ends_with(']') {
            in_entry = line == "[Desktop Entry]";
            continue;
        }
        if !in_entry {
            continue;
        }
        if let Some(v) = line.strip_prefix("Name=") {
            if name.is_empty() {
                name = v.trim().to_string();
            }
        } else if let Some(v) = line.strip_prefix("Exec=") {
            if exec.is_empty() {
                exec = v.trim().to_string();
            }
        }
    }
    if exec.is_empty() {
        return Err(format!("{} has no Exec= line", path.display()));
    }
    let mut words = Vec::new();
    for raw in exec.split_whitespace() {
        if matches!(raw, "%f" | "%F" | "%u" | "%U" | "%d" | "%D" | "%n" | "%N" | "%i" | "%c" | "%k" | "%v" | "%m") {
            continue;
        }
        let mut cleaned = raw.to_string();
        for code in ["%f", "%F", "%u", "%U", "%d", "%D", "%i", "%c", "%k"] {
            if cleaned.contains(code) {
                cleaned = cleaned.replace(code, "");
            }
        }
        if !cleaned.is_empty() {
            words.push(cleaned);
        }
    }
    if words.is_empty() {
        return Err(format!("{} Exec= line is empty after field codes", path.display()));
    }
    Ok(Desktop {
        path: path.to_path_buf(),
        name,
        exec: words,
    })
}

fn find_desktop(app: &str) -> Result<Desktop, String> {
    for dir in ["/usr/local/share/applications", "/usr/share/applications"] {
        let p = Path::new(dir).join(format!("{app}.desktop"));
        if p.is_file() {
            return parse_desktop(&p);
        }
    }
    Err(format!("no desktop entry for {app} under /usr/local/share/applications or /usr/share/applications"))
}

// --- X11 wire protocol (std-only), the same local-socket path Flair Shot uses ---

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

const X_GET_GEOMETRY: u8 = 14;
const X_INTERN_ATOM: u8 = 16;
const X_GET_PROPERTY: u8 = 20;
const X_TRANSLATE_COORDS: u8 = 40;

struct Geometry {
    width: u16,
    height: u16,
}

struct WinInfo {
    id: u32,
    x: i32,
    y: i32,
    w: u32,
    h: u32,
    title: String,
    pid: Option<u32>,
}

struct X11 {
    stream: UnixStream,
    root: u32,
    width: u16,
    height: u16,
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
        return Err(format!("X11 display '{display}' is remote"));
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
        Ok(p) if !p.is_empty() => PathBuf::from(p),
        _ => {
            let home = env::var("HOME").unwrap_or_else(|_| "/tmp".into());
            PathBuf::from(home).join(".Xauthority")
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
        if !(number == num.as_bytes() || number.is_empty()) {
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
        let _ = stream.set_read_timeout(Some(Duration::from_secs(10)));
        let _ = stream.set_write_timeout(Some(Duration::from_secs(10)));
        let (auth_name, auth_data) = match xauth_cookie(num) {
            Some((n, d)) => (n, d),
            None => (Vec::new(), Vec::new()),
        };
        let mut req = Vec::new();
        req.push(0x6c);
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
        // image_byte_order, bitmap_format_bit_order, bitmap_format_scanline_unit,
        // bitmap_format_scanline_pad, min_keycode, max_keycode (6 bytes) and the
        // 4-byte unused field: 10 bytes in total before the vendor string.
        c.skip(10)?;
        c.skip(vendor_len)?;
        c.pad4()?;
        for _ in 0..num_formats {
            c.skip(8)?;
        }
        let mut root = 0u32;
        let mut width = 0u16;
        let mut height = 0u16;
        for s in 0..num_screens {
            let s_root = c.u32()?;
            c.skip(4 * 4)?;
            let s_w = c.u16()?;
            let s_h = c.u16()?;
            c.skip(2 + 2 + 2 + 2)?;
            let _s_visual = c.u32()?;
            c.skip(3)?;
            let num_depths = c.u8()?;
            for _ in 0..num_depths {
                let _d = c.u8()?;
                c.skip(1)?;
                let n_visuals = c.u16()?;
                c.skip(4)?;
                for _ in 0..n_visuals {
                    c.skip(4 + 1 + 1 + 2 + 4 + 4 + 4 + 4)?;
                }
            }
            if s == 0 {
                root = s_root;
                width = s_w;
                height = s_h;
            }
        }
        if root == 0 || width == 0 || height == 0 {
            return Err("X server reported no usable screen".into());
        }
        Ok(X11 {
            stream,
            root,
            width,
            height,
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
        if head[0] == 0 {
            let code = head[1];
            let bad = le_u32(&head, 4);
            return Err(format!("X11 error {code} (resource {bad:#x})"));
        }
        if head[0] == 1 {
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
        } else {
            Ok(head.to_vec())
        }
    }

    fn request_reply(&mut self, opcode: u8, data: u8, body: &[u8]) -> Result<Vec<u8>, String> {
        self.send_request(opcode, data, body)?;
        loop {
            let pkt = self.read_raw_packet()?;
            if pkt[0] == 1 || pkt[0] == 0 {
                return Ok(pkt);
            }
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

    fn get_property(
        &mut self,
        window: u32,
        property: u32,
        long_length: u32,
    ) -> Result<(u8, Vec<u8>, usize), String> {
        let mut body = Vec::new();
        body.extend_from_slice(&window.to_le_bytes());
        body.extend_from_slice(&property.to_le_bytes());
        body.extend_from_slice(&0u32.to_le_bytes());
        body.extend_from_slice(&0u32.to_le_bytes());
        body.extend_from_slice(&long_length.to_le_bytes());
        let reply = self.request_reply(X_GET_PROPERTY, 0, &body)?;
        if reply.len() < 32 {
            return Err("short GetProperty reply".into());
        }
        let format = reply[1];
        let n_items = le_u32(&reply, 16) as usize;
        let need = if format == 32 { n_items * 4 } else { n_items };
        let data = &reply[32..];
        let buf = data[..need.min(data.len())].to_vec();
        Ok((format, buf, n_items))
    }

    fn property_u32s(&mut self, window: u32, name: &str) -> Result<Vec<u32>, String> {
        let atom = self.intern_atom(name)?;
        let (format, data, n) = self.get_property(window, atom, 4096)?;
        if format != 32 {
            return Ok(Vec::new());
        }
        let mut out = Vec::new();
        for i in 0..n.min(data.len() / 4) {
            out.push(le_u32(&data, i * 4));
        }
        Ok(out)
    }

    fn property_string(&mut self, window: u32, name: &str) -> Result<String, String> {
        let atom = self.intern_atom(name)?;
        let (format, data, _n) = self.get_property(window, atom, 1024)?;
        if format != 8 {
            return Ok(String::new());
        }
        Ok(String::from_utf8_lossy(&data).trim_matches('\0').to_string())
    }

    fn client_list(&mut self) -> Result<Vec<u32>, String> {
        let atom = self.intern_atom("_NET_CLIENT_LIST")?;
        let (format, data, n) = self.get_property(self.root, atom, 4096)?;
        if format != 32 {
            return Err("_NET_CLIENT_LIST is not a 32-bit property".into());
        }
        let mut out = Vec::new();
        for i in 0..n.min(data.len() / 4) {
            let id = le_u32(&data, i * 4);
            if id != 0 {
                out.push(id);
            }
        }
        Ok(out)
    }

    fn get_geometry(&mut self, drawable: u32) -> Result<Geometry, String> {
        let reply = self.request_reply(X_GET_GEOMETRY, 0, &drawable.to_le_bytes())?;
        if reply.len() < 24 {
            return Err("short GetGeometry reply".into());
        }
        Ok(Geometry {
            width: le_u16(&reply, 16),
            height: le_u16(&reply, 18),
        })
    }

    fn translate_coords(&mut self, src: u32, dst: u32) -> Result<(i32, i32), String> {
        let mut body = Vec::new();
        body.extend_from_slice(&src.to_le_bytes());
        body.extend_from_slice(&dst.to_le_bytes());
        body.extend_from_slice(&0i16.to_le_bytes());
        body.extend_from_slice(&0i16.to_le_bytes());
        let reply = self.request_reply(X_TRANSLATE_COORDS, 0, &body)?;
        if reply.len() < 16 {
            return Err("short TranslateCoords reply".into());
        }
        Ok((le_i16(&reply, 12) as i32, le_i16(&reply, 14) as i32))
    }

    fn window_info(&mut self, id: u32) -> Option<WinInfo> {
        let geom = self.get_geometry(id).ok()?;
        let (x, y) = self.translate_coords(id, self.root).ok()?;
        let mut title = self.property_string(id, "_NET_WM_NAME").unwrap_or_default();
        if title.is_empty() {
            title = self.property_string(id, "WM_NAME").unwrap_or_default();
        }
        let pid = self
            .property_u32s(id, "_NET_WM_PID")
            .ok()
            .and_then(|v| v.first().copied());
        Some(WinInfo {
            id,
            x,
            y,
            w: geom.width as u32,
            h: geom.height as u32,
            title,
            pid,
        })
    }

    fn info_for(&mut self, id: u32) -> Option<WinInfo> {
        if !self.client_list().ok()?.contains(&id) {
            return None;
        }
        self.window_info(id)
    }

    fn is_listed(&mut self, id: u32) -> bool {
        self.client_list().map(|l| l.contains(&id)).unwrap_or(false)
    }
}

fn child_pids(pid: i32) -> Vec<i32> {
    let Ok(text) = fs::read_to_string(format!("/proc/{pid}/task/{pid}/children")) else {
        return Vec::new();
    };
    text.split_whitespace()
        .filter_map(|s| s.parse::<i32>().ok())
        .collect()
}

fn descendants(pid: i32) -> Vec<i32> {
    let mut out = Vec::new();
    let mut stack = child_pids(pid);
    while let Some(p) = stack.pop() {
        out.push(p);
        stack.extend(child_pids(p));
    }
    out
}

fn child_alive(child: &mut Child) -> bool {
    matches!(child.try_wait(), Ok(None))
}

fn wait_new_window(
    x: &mut X11,
    before: &HashSet<u32>,
    root_pid: i32,
    expected_title: &str,
    timeout: Duration,
) -> Option<WinInfo> {
    let end = Instant::now() + timeout;
    let want = expected_title.to_lowercase();
    while Instant::now() < end {
        if let Ok(list) = x.client_list() {
            let tree = descendants(root_pid);
            for id in list {
                if before.contains(&id) {
                    continue;
                }
                let Some(info) = x.window_info(id) else {
                    continue;
                };
                if info.w < 150 || info.h < 120 {
                    continue;
                }
                let pid_match = info
                    .pid
                    .map(|p| p as i32 == root_pid || tree.contains(&(p as i32)))
                    .unwrap_or(false);
                let title_match = !want.is_empty() && !info.title.is_empty() && {
                    let t = info.title.to_lowercase();
                    t.contains(&want) || want.contains(&t)
                };
                if pid_match || title_match {
                    return Some(info);
                }
            }
        }
        thread::sleep(Duration::from_millis(250));
    }
    None
}

fn spawn_reader<R: Read + Send + 'static>(reader: R, sink: Arc<Mutex<Vec<String>>>) {
    thread::spawn(move || {
        let br = BufReader::new(reader);
        for line in br.lines().map_while(Result::ok) {
            if let Ok(mut guard) = sink.lock() {
                guard.push(line);
                if guard.len() > 500 {
                    let drop_to = guard.len() - 300;
                    guard.drain(0..drop_to);
                }
            }
        }
    });
}

struct Running {
    child: Child,
    captured: Option<Arc<Mutex<Vec<String>>>>,
}

fn launch(desktop: &Desktop, app: &str, store_pw_file: Option<&Path>) -> Result<Running, String> {
    let mut cmd = Command::new(&desktop.exec[0]);
    cmd.args(&desktop.exec[1..]);
    cmd.stdin(Stdio::null());
    let mut captured = None;
    if app == "flarium-store" {
        cmd.env("FLARIUM_STORE_AUTOTEST", "1");
        cmd.env("FLARIUM_STORE_AUTOTEST_ACTION", "install");
        cmd.env("FLARIUM_STORE_AUTOTEST_PACKAGE", STORE_BAD_PKG);
        cmd.env("FLARIUM_STORE_AUTOTEST_DELAY_MS", STORE_AUTOTEST_DELAY_MS);
        if let Some(pw) = store_pw_file {
            cmd.env("FLARIUM_STORE_AUTOTEST_PASSWORD_FILE", pw);
            cmd.env("FLARIUM_STORE_PASSWORD_FILE", pw);
        }
        cmd.stdout(Stdio::piped()).stderr(Stdio::piped());
        let sink = Arc::new(Mutex::new(Vec::new()));
        captured = Some(sink.clone());
        let mut child = cmd
            .spawn()
            .map_err(|e| format!("cannot run {}: {e}", desktop.exec[0]))?;
        if let Some(out) = child.stdout.take() {
            spawn_reader(out, sink.clone());
        }
        if let Some(err) = child.stderr.take() {
            spawn_reader(err, sink);
        }
        return Ok(Running { child, captured });
    }
    cmd.stdout(Stdio::null()).stderr(Stdio::null());
    let child = cmd
        .spawn()
        .map_err(|e| format!("cannot run {}: {e}", desktop.exec[0]))?;
    Ok(Running { child, captured })
}

fn store_error_seen(captured: &Arc<Mutex<Vec<String>>>) -> bool {
    let Ok(guard) = captured.lock() else {
        return false;
    };
    guard.iter().any(|line| {
        line.contains("FLARIUM_STORE_STATE")
            && line.contains("\"ok\":false")
            && line.contains(STORE_BAD_PKG)
    })
}

fn signal_tree(root_pid: i32, sig: i32) {
    let mut tree = descendants(root_pid);
    tree.reverse();
    for p in tree {
        unsafe {
            kill(p, sig);
        }
    }
    unsafe {
        kill(root_pid, sig);
    }
}

fn close_app(
    x: &mut X11,
    running: &mut Running,
    win_id: u32,
    app: &str,
    say: &mut Sayer,
) -> bool {
    let root_pid = running.child.id() as i32;
    signal_tree(root_pid, SIGTERM);
    let end = Instant::now() + Duration::from_secs(6);
    let mut gone = false;
    while Instant::now() < end {
        if !x.is_listed(win_id) {
            gone = true;
            break;
        }
        thread::sleep(Duration::from_millis(200));
    }
    if !gone {
        signal_tree(root_pid, SIGKILL);
        let end2 = Instant::now() + Duration::from_secs(5);
        while Instant::now() < end2 {
            if !x.is_listed(win_id) {
                gone = true;
                break;
            }
            thread::sleep(Duration::from_millis(200));
        }
    }
    let end3 = Instant::now() + Duration::from_secs(2);
    while child_alive(&mut running.child) && Instant::now() < end3 {
        thread::sleep(Duration::from_millis(100));
    }
    if child_alive(&mut running.child) {
        let _ = running.child.kill();
        let _ = running.child.wait();
    }
    if gone {
        say.say(&format!(
            "apps: window {app} closed ok (window 0x{win_id:x} no longer in _NET_CLIENT_LIST)"
        ));
    } else {
        say.say(&format!(
            "apps: window {app} close FAILED (window 0x{win_id:x} still in _NET_CLIENT_LIST)"
        ));
    }
    gone
}

struct Options {
    store_password: Option<String>,
    hold: Duration,
    store_only: bool,
}

fn parse_args() -> Result<Options, String> {
    let mut password = env::var("FLARIUM_STORE_PASSWORD").ok().filter(|s| !s.is_empty());
    let mut hold = 10.0f64;
    let mut store_only = false;
    let args: Vec<String> = env::args().skip(1).collect();
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--store-only" => {
                store_only = true;
            }
            "--store-password" => {
                i += 1;
                if i >= args.len() {
                    return Err("--store-password needs a value".into());
                }
                password = Some(args[i].clone());
            }
            "--hold" => {
                i += 1;
                if i >= args.len() {
                    return Err("--hold needs seconds".into());
                }
                hold = args[i]
                    .parse::<f64>()
                    .map_err(|_| format!("invalid --hold value '{}'", args[i]))?;
            }
            other => return Err(format!("unknown argument: {other}")),
        }
        i += 1;
    }
    if hold < 3.0 {
        hold = 3.0;
    }
    Ok(Options {
        store_password: password,
        hold: Duration::from_secs_f64(hold),
        store_only,
    })
}

fn write_password_file(pw: &str) -> Result<TempFile, String> {
    let path = env::temp_dir().join(format!("flarium-window-proof-{}.pw", std::process::id()));
    let mut file = OpenOptions::new()
        .write(true)
        .create(true)
        .truncate(true)
        .mode(0o600)
        .open(&path)
        .map_err(|e| format!("cannot create password file {}: {e}", path.display()))?;
    writeln!(file, "{}", pw.replace(['\r', '\n'], ""))
        .map_err(|e| format!("cannot write password file {}: {e}", path.display()))?;
    let _ = file.sync_all();
    Ok(TempFile(path))
}

fn run() -> Result<i32, String> {
    let opts = parse_args()?;
    let mut say = Sayer::new();
    say.say(&format!(
        "apps: window proof start (connecting to X display={})",
        env::var("DISPLAY").unwrap_or_else(|_| "?".into())
    ));
    let mut x = match X11::connect() {
        Ok(x) => x,
        Err(e) => {
            say.say(&format!("apps: window proof FAILED (no X display: {e})"));
            say.say("apps: window proof done FAILED (no X display)");
            return Ok(1);
        }
    };
    say.say(&format!(
        "apps: window proof display ok (screen {}x{}, desktop entries from /usr/local/share/applications)",
        x.width, x.height
    ));

    let pw_guard = match &opts.store_password {
        Some(pw) => match write_password_file(pw) {
            Ok(g) => Some(g),
            Err(e) => {
                say.say(&format!("apps: window proof FAILED ({e})"));
                say.say("apps: window proof done FAILED (store password file)");
                return Ok(1);
            }
        },
        None => None,
    };

    let mut failures = 0usize;
    let apps: Vec<&str> = if opts.store_only { vec!["flarium-store"] } else { APPS.to_vec() };
    let app_count = apps.len();
    for app in apps {
        let desktop = match find_desktop(app) {
            Ok(d) => d,
            Err(e) => {
                failures += 1;
                say.say(&format!("apps: window {app} FAILED (desktop entry: {e})"));
                continue;
            }
        };
        let before: HashSet<u32> = x.client_list().unwrap_or_default().into_iter().collect();
        let pw_path = pw_guard.as_ref().map(|g| g.0.as_path());
        let mut running = match launch(&desktop, app, if app == "flarium-store" { pw_path } else { None }) {
            Ok(r) => r,
            Err(e) => {
                failures += 1;
                say.say(&format!("apps: window {app} FAILED ({e})"));
                continue;
            }
        };
        let root_pid = running.child.id() as i32;
        let info = match wait_new_window(&mut x, &before, root_pid, &desktop.name, Duration::from_secs(25)) {
            Some(i) => i,
            None => {
                failures += 1;
                say.say(&format!(
                    "apps: window {app} FAILED (no new X window mapped within 25s for desktop entry {} ({}) )",
                    desktop.path.display(),
                    desktop.name
                ));
                signal_tree(root_pid, SIGKILL);
                let _ = running.child.wait();
                continue;
            }
        };
        // The window first maps at the toolkit fallback size, then plasmawindowed
        // applies the QML Layout.minimumWidth/minimumHeight. Wait for two equal
        // geometry readings so the rectangle reported and judged is the real
        // settled app window, not the first 160x160 frame.
        thread::sleep(Duration::from_millis(900));
        let mut info = x.info_for(info.id).unwrap_or(info);
        let mut last = (info.x, info.y, info.w, info.h);
        let mut stable = 0;
        let settle_end = Instant::now() + Duration::from_secs(6);
        while Instant::now() < settle_end {
            if let Some(cur) = x.info_for(info.id) {
                info = cur;
            }
            let now = (info.x, info.y, info.w, info.h);
            if now == last && now.2 >= 150 && now.3 >= 120 {
                stable += 1;
                if stable >= 2 {
                    break;
                }
            } else {
                stable = 0;
                last = now;
            }
            thread::sleep(Duration::from_millis(350));
        }
        if info.w < 150 || info.h < 120 || !x.is_listed(info.id) {
            failures += 1;
            say.say(&format!(
                "apps: window {app} FAILED (window 0x{:x} vanished or is too small: {}x{})",
                info.id, info.w, info.h
            ));
            close_app(&mut x, &mut running, info.id, app, &mut say);
            continue;
        }
        let pid_text = info.pid.map(|p| p.to_string()).unwrap_or_else(|| "unknown".into());
        say.say(&format!(
            "apps: window {app} shown {}x{} at {},{} title=\"{}\" pid={} entry={} exec=\"{}\"",
            info.w,
            info.h,
            info.x,
            info.y,
            clean_text(&info.title),
            pid_text,
            desktop.path.display(),
            clean_text(&desktop.exec.join(" "))
        ));

        let mut ok = true;
        if app == "flarium-store" {
            let captured = running.captured.clone();
            let end = Instant::now() + Duration::from_secs(60);
            let mut seen = false;
            while Instant::now() < end {
                if captured.as_ref().map(store_error_seen).unwrap_or(false) {
                    seen = true;
                    break;
                }
                if !child_alive(&mut running.child) {
                    break;
                }
                thread::sleep(Duration::from_millis(250));
            }
            if seen {
                thread::sleep(Duration::from_millis(1500));
            }
            let current = x.info_for(info.id);
            let alive = child_alive(&mut running.child);
            if !seen || current.is_none() || !alive {
                ok = false;
                let last = captured
                    .as_ref()
                    .and_then(|c| c.lock().ok().and_then(|g| g.last().cloned()))
                    .unwrap_or_default();
                say.say(&format!(
                    "apps: window flarium-store FAILED (error state shown={} window_listed={} process_alive={} last=\"{}\")",
                    seen,
                    current.is_some(),
                    alive,
                    clean_text(&last)
                ));
            } else {
                let cur = current.unwrap();
                info = cur;
                say.say(&format!(
                    "apps: window flarium-store error-up {}x{} at {},{} package={} title=\"{}\" pid={}",
                    info.w,
                    info.h,
                    info.x,
                    info.y,
                    STORE_BAD_PKG,
                    clean_text(&info.title),
                    pid_text
                ));
                thread::sleep(opts.hold);
                let still = x.info_for(info.id).is_some() && child_alive(&mut running.child);
                if still {
                    say.say(&format!(
                        "apps: window flarium-store error-still-open ok (window 0x{:x} still listed, process {} alive after {}s)",
                        info.id,
                        root_pid,
                        opts.hold.as_secs()
                    ));
                } else {
                    ok = false;
                    say.say(&format!(
                        "apps: window flarium-store error-still-open FAILED (window listed={} process_alive={})",
                        x.is_listed(info.id),
                        child_alive(&mut running.child)
                    ));
                }
            }
        } else {
            thread::sleep(opts.hold);
            let still = x.info_for(info.id).is_some() && child_alive(&mut running.child);
            if still {
                say.say(&format!(
                    "apps: window {app} still-open ok (window 0x{:x} still listed, process {} alive after {}s)",
                    info.id,
                    root_pid,
                    opts.hold.as_secs()
                ));
            } else {
                ok = false;
                say.say(&format!(
                    "apps: window {app} still-open FAILED (window listed={} process_alive={})",
                    x.is_listed(info.id),
                    child_alive(&mut running.child)
                ));
            }
        }
        let closed = close_app(&mut x, &mut running, info.id, app, &mut say);
        if !ok || !closed {
            failures += 1;
        }
    }

    if failures == 0 {
        if opts.store_only {
            say.say("apps: window proof done ok (Store desktop entry opened a real window and showed the error state)");
        } else {
            say.say(&format!("apps: window proof done ok (all {app_count} desktop entries opened real windows)"));
        }
        Ok(0)
    } else {
        say.say(&format!("apps: window proof done FAILED ({failures} of {app_count} apps failed)"));
        Ok(1)
    }
}

fn main() {
    let code = match run() {
        Ok(c) => c,
        Err(e) => {
            let mut say = Sayer::new();
            say.say(&format!("apps: window proof FAILED ({e})"));
            say.say("apps: window proof done FAILED");
            1
        }
    };
    std::process::exit(code);
}
