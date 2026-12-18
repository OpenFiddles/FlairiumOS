//! flarium-auth -- password and login decisions in Rust.
//!
//!   flarium-auth --decide [USER]   print root | no-password | prompt
//!   flarium-auth --verify USER     read a password from stdin, print accept/refuse
//!
//! FLARIUM_LOGIN_PASSWD and FLARIUM_LOGIN_SHADOW override the files, as
//! flarium-login documents.

use std::io::{self, Read};
use std::path::PathBuf;

fn passwd_path() -> PathBuf {
    PathBuf::from(std::env::var("FLARIUM_LOGIN_PASSWD").unwrap_or_else(|_| flarium_userland::PASSWD.to_string()))
}

fn shadow_path() -> PathBuf {
    PathBuf::from(std::env::var("FLARIUM_LOGIN_SHADOW").unwrap_or_else(|_| flarium_userland::SHADOW.to_string()))
}

fn resolve_user() -> String {
    // Matches flarium-login: setup.conf USERNAME, else first local non-root
    // account (uid 1000..65533), else empty.
    if let Ok(conf) = std::fs::read_to_string("/etc/flarium/setup.conf") {
        for line in conf.lines() {
            if let Some(v) = line.strip_prefix("USERNAME=") {
                if !v.is_empty() && v != "root" {
                    return v.to_string();
                }
            }
        }
    }
    if let Ok(text) = std::fs::read_to_string(passwd_path()) {
        for line in text.lines() {
            let f: Vec<&str> = line.split(':').collect();
            if f.len() >= 3 {
                if let Ok(uid) = f[2].parse::<u32>() {
                    if (1000..65534).contains(&uid) {
                        return f[0].to_string();
                    }
                }
            }
        }
    }
    String::new()
}

fn decide(user: &str) -> &'static str {
    if user.is_empty() || user == "root" || flarium_userland::find_user_in(&passwd_path(), user).is_none() {
        return "root";
    }
    match flarium_userland::shadow_hash_in(&shadow_path(), user) {
        None => "root",
        Some(hash) if flarium_userland::is_locked_hash(&hash) => "no-password",
        Some(_) => "prompt",
    }
}

fn verify(user: &str, password: &str) -> bool {
    let Some(hash) = flarium_userland::shadow_hash_in(&shadow_path(), user) else {
        return false;
    };
    flarium_userland::verify_password(password, &hash)
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.first().map(|s| s.as_str()) {
        Some("--decide") => {
            let user = args.get(1).cloned().unwrap_or_else(resolve_user);
            println!("{}", decide(&user));
        }
        Some("--verify") => {
            let Some(user) = args.get(1) else {
                eprintln!("usage: flarium-auth --verify USER");
                std::process::exit(2);
            };
            let mut pw = String::new();
            let stdin = io::stdin();
            let _ = stdin.read_line(&mut pw);
            let pw = pw.trim_end_matches(['\r', '\n']);
            if verify(user, pw) {
                println!("accept");
            } else {
                println!("refuse");
                std::process::exit(1);
            }
        }
        Some("--version") | Some("-v") => {
            println!("{}", flarium_userland::version_line("flarium-auth"));
        }
        _ => {
            eprintln!("usage: flarium-auth --decide [USER] | --verify USER");
            std::process::exit(2);
        }
    }
}
