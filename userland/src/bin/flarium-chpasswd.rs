//! flarium-chpasswd -- read "user:password" lines from stdin and update /etc/shadow.

use std::io::{self, Read};
use std::path::Path;

fn main() {
    let mut buf = String::new();
    if io::stdin().read_to_string(&mut buf).is_err() {
        eprintln!("flarium-chpasswd: cannot read stdin");
        std::process::exit(1);
    }
    let mut failed = false;
    for line in buf.lines() {
        if line.is_empty() {
            continue;
        }
        let Some((user, password)) = line.split_once(':') else {
            eprintln!("flarium-chpasswd: expected user:password");
            failed = true;
            continue;
        };
        if flarium_userland::find_user(user).is_none() {
            eprintln!("flarium-chpasswd: unknown user {}", user);
            failed = true;
            continue;
        }
        let hash = if password.is_empty() {
            String::new()
        } else {
            match flarium_userland::hash_password(password) {
                Ok(h) => h,
                Err(e) => {
                    eprintln!("flarium-chpasswd: {}", e);
                    failed = true;
                    continue;
                }
            }
        };
        if let Err(e) = flarium_userland::update_field(Path::new(flarium_userland::SHADOW), user, 1, &hash) {
            eprintln!("flarium-chpasswd: {}", e);
            failed = true;
        }
    }
    if failed {
        std::process::exit(1);
    }
}
