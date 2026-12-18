//! Shared helpers for the FlariumOS Rust userland.
//!
//! Everything here is plain Rust with libc for the few operations std does
//! not expose (setuid, mount, reboot, terminals). No C code is added.

use std::fs;
use std::io::Write;
use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};
use std::path::Path;

pub const PASSWD: &str = "/etc/passwd";
pub const SHADOW: &str = "/etc/shadow";
pub const GROUP: &str = "/etc/group";

#[derive(Debug, Clone)]
pub struct User {
    pub name: String,
    pub passwd: String,
    pub uid: u32,
    pub gid: u32,
    pub gecos: String,
    pub home: String,
    pub shell: String,
}

impl User {
    fn from_line(line: &str) -> Option<User> {
        let f: Vec<&str> = line.split(':').collect();
        if f.len() < 7 {
            return None;
        }
        Some(User {
            name: f[0].to_string(),
            passwd: f[1].to_string(),
            uid: f[2].parse().ok()?,
            gid: f[3].parse().ok()?,
            gecos: f[4].to_string(),
            home: f[5].to_string(),
            shell: f[6].to_string(),
        })
    }
}

pub fn find_user(name: &str) -> Option<User> {
    find_user_in(Path::new(PASSWD), name)
}

pub fn find_user_in(path: &Path, name: &str) -> Option<User> {
    let text = fs::read_to_string(path).ok()?;
    for line in text.lines() {
        if let Some(u) = User::from_line(line) {
            if u.name == name {
                return Some(u);
            }
        }
    }
    None
}

pub fn find_uid(uid: u32) -> Option<User> {
    let text = fs::read_to_string(PASSWD).ok()?;
    for line in text.lines() {
        if let Some(u) = User::from_line(line) {
            if u.uid == uid {
                return Some(u);
            }
        }
    }
    None
}

/// The password field from /etc/shadow for one user.
pub fn shadow_hash(user: &str) -> Option<String> {
    shadow_hash_in(Path::new(SHADOW), user)
}

pub fn shadow_hash_in(path: &Path, user: &str) -> Option<String> {
    let text = fs::read_to_string(path).ok()?;
    for line in text.lines() {
        let mut it = line.split(':');
        if it.next() == Some(user) {
            return it.next().map(|s| s.to_string());
        }
    }
    None
}

/// Write a file through a temporary file in the same directory, then rename.
pub fn write_atomic(path: &Path, content: &str, mode: Option<u32>) -> std::io::Result<()> {
    let dir = path.parent().unwrap_or(Path::new("."));
    let tmp = dir.join(format!(
        ".{}.tmp.{}",
        path.file_name().and_then(|s| s.to_str()).unwrap_or("file"),
        std::process::id()
    ));
    if let Some(m) = mode {
        let mut f = fs::OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(true)
            .mode(m)
            .open(&tmp)?;
        f.write_all(content.as_bytes())?;
        f.sync_all().ok();
        fs::set_permissions(&tmp, fs::Permissions::from_mode(m))?;
    } else {
        fs::write(&tmp, content)?;
        if let Ok(meta) = fs::metadata(path) {
            fs::set_permissions(&tmp, meta.permissions()).ok();
        }
    }
    fs::rename(&tmp, path)
}

/// Replace one field of a colon-separated record (field 1 is the second field,
/// the password hash in /etc/shadow). Keeps every other field byte-for-byte.
pub fn update_field(path: &Path, user: &str, field: usize, value: &str) -> Result<(), String> {
    let text = fs::read_to_string(path).map_err(|e| format!("{}: {}", path.display(), e))?;
    let mut found = false;
    let mut out = String::new();
    for line in text.lines() {
        let mut fields: Vec<String> = line.split(':').map(|s| s.to_string()).collect();
        if fields.first().map(|s| s.as_str()) == Some(user) {
            if field >= fields.len() {
                return Err(format!("{}: short entry for {}", path.display(), user));
            }
            fields[field] = value.to_string();
            found = true;
            out.push_str(&fields.join(":"));
        } else {
            out.push_str(line);
        }
        out.push('\n');
    }
    if !found {
        return Err(format!("{}: no entry for {}", path.display(), user));
    }
    let mode = fs::metadata(path)
        .map(|m| m.permissions().mode() & 0o7777)
        .unwrap_or(0o600);
    write_atomic(path, &out, Some(if path == Path::new(SHADOW) { 0o600 } else { mode }))
        .map_err(|e| e.to_string())
}

pub fn hash_password(password: &str) -> Result<String, String> {
    let params = sha_crypt::Sha512Params::default();
    sha_crypt::sha512_simple(password, &params).map_err(|e| format!("hash failed: {:?}", e))
}

/// Check a password against a crypt hash. Only SHA-512 crypt ($6$) is
/// produced on FlariumOS (flarium-setup, flarium-install.py, flarium-install.rs),
/// and this checks exactly that format.
pub fn verify_password(password: &str, hash: &str) -> bool {
    if hash.is_empty() || hash.starts_with('!') || hash.starts_with('*') {
        return false;
    }
    if !hash.starts_with("$6$") {
        return false;
    }
    sha_crypt::sha512_check(password, hash).is_ok()
}

pub fn is_locked_hash(hash: &str) -> bool {
    hash.is_empty() || hash.starts_with('!') || hash.starts_with('*')
}

/// Next unused uid/gid at or above 1000, below 65534.
pub fn next_id() -> u32 {
    let mut used = vec![false; 65535];
    for path in [PASSWD, GROUP] {
        if let Ok(text) = fs::read_to_string(path) {
            for line in text.lines() {
                let f: Vec<&str> = line.split(':').collect();
                let id = if path == PASSWD { f.get(2) } else { f.get(2) };
                if let Some(n) = id.and_then(|s| s.parse::<u32>().ok()) {
                    if (n as usize) < used.len() {
                        used[n as usize] = true;
                    }
                }
            }
        }
    }
    for id in 1000..65534u32 {
        if !used[id as usize] {
            return id;
        }
    }
    1000
}

pub fn version_line(name: &str) -> String {
    format!("{} {}", name, env!("CARGO_PKG_VERSION"))
}

/// C string helper for libc paths.
pub fn cstr(s: &str) -> std::ffi::CString {
    std::ffi::CString::new(s).unwrap_or_else(|_| std::ffi::CString::new("").unwrap())
}
