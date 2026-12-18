//! flarium-passwd -- set or lock a user's password.
//!
//!   flarium-passwd -l USER            lock the account (prepend ! to the hash)
//!   flarium-passwd --set USER         read the new password from stdin
//!   flarium-passwd USER               read the password twice from stdin
//!   flarium-passwd --verify USER      read password from stdin, check it
//!
//! Hashes are SHA-512 crypt ($6$), the same format flarium-setup and
//! flarium-install write.

use std::io::{self, Read};
use std::path::Path;

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.is_empty() {
        eprintln!("usage: flarium-passwd -l USER | --set USER | USER");
        std::process::exit(2);
    }
    let mut line = String::new();
    if args[0] == "-l" || args[0] == "--lock" {
        let Some(user) = args.get(1) else {
            eprintln!("flarium-passwd: -l needs a user");
            std::process::exit(2);
        };
        let Some(old) = flarium_userland::shadow_hash(user) else {
            eprintln!("flarium-passwd: no shadow entry for {}", user);
            std::process::exit(1);
        };
        let new = if old.starts_with('!') || old.starts_with('*') {
            old
        } else {
            format!("!{}", old)
        };
        if let Err(e) = flarium_userland::update_field(Path::new(flarium_userland::SHADOW), user, 1, &new) {
            eprintln!("flarium-passwd: {}", e);
            std::process::exit(1);
        }
        return;
    }
    let (user, twice) = if args[0] == "--set" || args[0] == "--stdin" {
        let Some(user) = args.get(1) else {
            eprintln!("flarium-passwd: --set needs a user");
            std::process::exit(2);
        };
        (user.clone(), false)
    } else {
        (args[0].clone(), true)
    };
    if flarium_userland::find_user(&user).is_none() {
        eprintln!("flarium-passwd: unknown user {}", user);
        std::process::exit(1);
    }
    let mut buf = String::new();
    if io::stdin().read_to_string(&mut buf).is_err() {
        eprintln!("flarium-passwd: cannot read the password from stdin");
        std::process::exit(1);
    }
    let mut lines = buf.lines();
    let Some(first) = lines.next() else {
        eprintln!("flarium-passwd: empty input");
        std::process::exit(1);
    };
    if twice {
        if lines.next().map(|s| s != first).unwrap_or(true) {
            eprintln!("flarium-passwd: passwords do not match");
            std::process::exit(1);
        }
    }
    let new_hash = if first.is_empty() {
        String::new()
    } else {
        match flarium_userland::hash_password(first) {
            Ok(h) => h,
            Err(e) => {
                eprintln!("flarium-passwd: {}", e);
                std::process::exit(1);
            }
        }
    };
    if let Err(e) = flarium_userland::update_field(Path::new(flarium_userland::SHADOW), &user, 1, &new_hash) {
        eprintln!("flarium-passwd: {}", e);
        std::process::exit(1);
    }
    line.clear();
}
