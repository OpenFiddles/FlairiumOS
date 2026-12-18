//! flarium-useradd -- add a local user, BusyBox adduser style.
//!
//!   flarium-useradd [-D] [-s SHELL] [-h HOME] [-u UID] USER
//!
//! Writes /etc/passwd, /etc/shadow and /etc/group, creates the home
//! directory and seeds it from /etc/skel. Pure Rust.

use std::fs;
use std::os::unix::fs::{symlink, PermissionsExt};
use std::path::Path;

fn usage() -> ! {
    eprintln!("usage: flarium-useradd [-D] [-s SHELL] [-h HOME] [-u UID] USER");
    std::process::exit(2);
}

fn valid_name(s: &str) -> bool {
    !s.is_empty()
        && s.chars().next().map(|c| c.is_ascii_lowercase() || c == '_').unwrap_or(false)
        && s.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_' || c == '-')
}

fn copy_skel(src: &Path, dst: &Path, uid: u32, gid: u32) {
    let entries = match fs::read_dir(src) {
        Ok(e) => e,
        Err(_) => return,
    };
    for entry in entries.flatten() {
        let from = entry.path();
        let to = dst.join(entry.file_name());
        let Ok(meta) = fs::symlink_metadata(&from) else { continue };
        let kind = meta.file_type();
        if kind.is_dir() {
            let _ = fs::create_dir_all(&to);
            let _ = fs::set_permissions(&to, fs::Permissions::from_mode(meta.permissions().mode() & 0o7777));
            unsafe {
                libc::chown(flarium_userland::cstr(to.to_str().unwrap_or("")).as_ptr(), uid, gid);
            }
            copy_skel(&from, &to, uid, gid);
        } else if kind.is_symlink() {
            if let Ok(target) = fs::read_link(&from) {
                let _ = fs::remove_file(&to);
                let _ = symlink(&target, &to);
                unsafe {
                    libc::lchown(flarium_userland::cstr(to.to_str().unwrap_or("")).as_ptr(), uid, gid);
                }
            }
        } else if kind.is_file() {
            if fs::copy(&from, &to).is_ok() {
                let _ = fs::set_permissions(&to, fs::Permissions::from_mode(meta.permissions().mode() & 0o7777));
                unsafe {
                    libc::chown(flarium_userland::cstr(to.to_str().unwrap_or("")).as_ptr(), uid, gid);
                }
            }
        }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mut shell = "/bin/sh".to_string();
    let mut home: Option<String> = None;
    let mut uid: Option<u32> = None;
    let mut name: Option<String> = None;
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "-D" | "--disabled-password" => {}
            "-S" | "--system" => {}
            "-s" | "--shell" => {
                i += 1;
                if i >= args.len() {
                    usage();
                }
                shell = args[i].clone();
            }
            "-h" | "--home" => {
                i += 1;
                if i >= args.len() {
                    usage();
                }
                home = Some(args[i].clone());
            }
            "-u" | "--uid" => {
                i += 1;
                if i >= args.len() {
                    usage();
                }
                uid = args[i].parse().ok();
            }
            "-G" => {
                // extra group handling is done with flarium-addgroup
                i += 1;
            }
            "-g" => {
                i += 1;
            }
            a if a.starts_with('-') => usage(),
            a => {
                if name.is_some() {
                    usage();
                }
                name = Some(a.to_string());
            }
        }
        i += 1;
    }
    let Some(name) = name else { usage() };
    if !valid_name(&name) {
        eprintln!("flarium-useradd: invalid user name '{}'", name);
        std::process::exit(1);
    }
    if flarium_userland::find_user(&name).is_some() {
        eprintln!("flarium-useradd: user '{}' already exists", name);
        std::process::exit(1);
    }
    let uid = match uid {
        Some(u) => u,
        None => flarium_userland::next_id(),
    };
    // Use a group with the same name if one exists, else create one.
    let mut group_lines = fs::read_to_string(flarium_userland::GROUP).unwrap_or_default();
    let mut gid = uid;
    let mut have_group = false;
    for line in group_lines.lines() {
        let f: Vec<&str> = line.split(':').collect();
        if f.len() >= 3 && f[0] == name {
            gid = f[2].parse().unwrap_or(uid);
            have_group = true;
        }
        if f.len() >= 3 && f[2].parse::<u32>().ok() == Some(gid) && !have_group {
            gid = flarium_userland::next_id();
        }
    }
    if !have_group {
        if !group_lines.is_empty() && !group_lines.ends_with('\n') {
            group_lines.push('\n');
        }
        group_lines.push_str(&format!("{}:x:{}:\n", name, gid));
        if let Err(e) = flarium_userland::write_atomic(Path::new(flarium_userland::GROUP), &group_lines, None) {
            eprintln!("flarium-useradd: cannot write /etc/group: {}", e);
            std::process::exit(1);
        }
    }
    let home = home.unwrap_or_else(|| format!("/home/{}", name));
    let mut passwd = fs::read_to_string(flarium_userland::PASSWD).unwrap_or_default();
    if !passwd.is_empty() && !passwd.ends_with('\n') {
        passwd.push('\n');
    }
    passwd.push_str(&format!("{}:x:{}:{}:{}:{}:{}\n", name, uid, gid, name, home, shell));
    if let Err(e) = flarium_userland::write_atomic(Path::new(flarium_userland::PASSWD), &passwd, None) {
        eprintln!("flarium-useradd: cannot write /etc/passwd: {}", e);
        std::process::exit(1);
    }
    let mut shadow = fs::read_to_string(flarium_userland::SHADOW).unwrap_or_default();
    if !shadow.is_empty() && !shadow.ends_with('\n') {
        shadow.push('\n');
    }
    shadow.push_str(&format!("{}:!:20000:0:99999:7:::\n", name));
    if let Err(e) = flarium_userland::write_atomic(Path::new(flarium_userland::SHADOW), &shadow, Some(0o600)) {
        eprintln!("flarium-useradd: cannot write /etc/shadow: {}", e);
        std::process::exit(1);
    }
    let _ = fs::create_dir_all(Path::new(&home).parent().unwrap_or(Path::new("/home")));
    if let Err(e) = fs::create_dir_all(&home) {
        eprintln!("flarium-useradd: cannot create {}: {}", home, e);
        std::process::exit(1);
    }
    let _ = fs::set_permissions(&home, fs::Permissions::from_mode(0o755));
    let c_home = flarium_userland::cstr(&home);
    unsafe {
        libc::chown(c_home.as_ptr(), uid, gid);
    }
    copy_skel(Path::new("/etc/skel"), Path::new(&home), uid, gid);
    println!("flarium-useradd: created user {} (uid {} gid {})", name, uid, gid);
}
