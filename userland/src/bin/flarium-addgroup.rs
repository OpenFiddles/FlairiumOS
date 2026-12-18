//! flarium-addgroup -- add a group or add a user to a group.
//!
//!   flarium-addgroup GROUP              create a group
//!   flarium-addgroup USER GROUP         add USER to GROUP (BusyBox syntax)

use std::fs;
use std::path::Path;

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.len() != 1 && args.len() != 2 {
        eprintln!("usage: flarium-addgroup GROUP | flarium-addgroup USER GROUP");
        std::process::exit(2);
    }
    let path = Path::new(flarium_userland::GROUP);
    let text = fs::read_to_string(path).unwrap_or_default();
    if args.len() == 2 {
        let (user, group) = (&args[0], &args[1]);
        if flarium_userland::find_user(user).is_none() {
            eprintln!("flarium-addgroup: unknown user '{}'", user);
            std::process::exit(1);
        }
        let mut found = false;
        let mut out = String::new();
        for line in text.lines() {
            let f: Vec<&str> = line.split(':').collect();
            if f.len() >= 4 && f[0] == group {
                found = true;
                let mut members: Vec<&str> = f[3].split(',').filter(|s| !s.is_empty()).collect();
                if !members.contains(&user.as_str()) {
                    members.push(user);
                }
                out.push_str(&format!("{}:{}:{}:{}\n", f[0], f[1], f[2], members.join(",")));
            } else {
                out.push_str(line);
                out.push('\n');
            }
        }
        if !found {
            eprintln!("flarium-addgroup: unknown group '{}'", group);
            std::process::exit(1);
        }
        if let Err(e) = flarium_userland::write_atomic(path, &out, None) {
            eprintln!("flarium-addgroup: {}", e);
            std::process::exit(1);
        }
        return;
    }
    let group = &args[0];
    if text.lines().any(|l| l.split(':').next() == Some(group.as_str())) {
        return; // BusyBox addgroup is quiet when the group exists
    }
    let gid = flarium_userland::next_id();
    let mut out = text;
    if !out.is_empty() && !out.ends_with('\n') {
        out.push('\n');
    }
    out.push_str(&format!("{}:x:{}:\n", group, gid));
    if let Err(e) = flarium_userland::write_atomic(path, &out, None) {
        eprintln!("flarium-addgroup: {}", e);
        std::process::exit(1);
    }
}
