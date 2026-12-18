//! flarium-su -- switch user, BusyBox su compatible enough for FlairiumOS.
//!
//!   su -l USER -c COMMAND
//!   su [-l] [-s SHELL] [-c COMMAND] [USER]
//!
//! Installed setuid root. A non-root caller must give the target account's
//! password; root needs none. The password hash is checked in Rust against
//! /etc/shadow (SHA-512 crypt).

use std::ffi::CString;
use std::io::{self, Write};
use std::os::unix::process::CommandExt;
use std::process::Command;

fn usage() -> ! {
    eprintln!("usage: su [-l] [-s SHELL] [-c COMMAND] [USER]");
    std::process::exit(2);
}

fn read_password(prompt: &str) -> String {
    let _ = write!(io::stderr(), "{}", prompt);
    let _ = io::stderr().flush();
    let is_tty = unsafe { libc::isatty(0) } == 1;
    let mut old: libc::termios = unsafe { std::mem::zeroed() };
    if is_tty && unsafe { libc::tcgetattr(0, &mut old) } == 0 {
        let mut term = old;
        term.c_lflag &= !libc::ECHO;
        unsafe {
            libc::tcsetattr(0, libc::TCSANOW, &term);
        }
    }
    let mut pw = String::new();
    let _ = io::stdin().read_line(&mut pw);
    if is_tty {
        unsafe {
            libc::tcsetattr(0, libc::TCSANOW, &old);
        }
        let _ = writeln!(io::stderr());
    }
    pw.trim_end_matches(['\r', '\n']).to_string()
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mut login = false;
    let mut command: Option<String> = None;
    let mut shell: Option<String> = None;
    let mut target: Option<String> = None;
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "-l" | "--login" | "-" => login = true,
            "-c" | "--command" => {
                i += 1;
                if i >= args.len() {
                    usage();
                }
                command = Some(args[i].clone());
            }
            "-s" | "--shell" => {
                i += 1;
                if i >= args.len() {
                    usage();
                }
                shell = Some(args[i].clone());
            }
            "-p" | "--preserve-environment" => {}
            "--" => {
                i += 1;
                if i < args.len() && target.is_none() {
                    target = Some(args[i].clone());
                }
            }
            a if a.starts_with('-') => usage(),
            a => {
                if target.is_none() {
                    target = Some(a.to_string());
                } else {
                    usage();
                }
            }
        }
        i += 1;
    }
    let target = target.unwrap_or_else(|| "root".to_string());
    let Some(user) = flarium_userland::find_user(&target) else {
        eprintln!("su: unknown user {}", target);
        std::process::exit(1);
    };
    let caller = unsafe { libc::getuid() };
    if caller != 0 {
        let pw = read_password("Password: ");
        let ok = flarium_userland::shadow_hash(&target)
            .map(|h| flarium_userland::verify_password(&pw, &h))
            .unwrap_or(false);
        if !ok {
            eprintln!("su: incorrect password");
            std::process::exit(1);
        }
    }
    let shell = shell.unwrap_or_else(|| {
        if user.shell.is_empty() { "/bin/sh".to_string() } else { user.shell.clone() }
    });
    if user.uid != 0 || caller != 0 {
        let c_name = CString::new(user.name.clone()).unwrap_or_default();
        unsafe {
            let _ = libc::initgroups(c_name.as_ptr(), user.gid as libc::gid_t);
            if libc::setgid(user.gid as libc::gid_t) != 0 {
                eprintln!("su: setgid failed: {}", std::io::Error::last_os_error());
                std::process::exit(1);
            }
            if libc::setuid(user.uid as libc::uid_t) != 0 {
                eprintln!("su: setuid failed: {}", std::io::Error::last_os_error());
                std::process::exit(1);
            }
        }
    }
    if login {
        // A login shell gets a clean environment, like login(1) and su -l:
        // variables exported by the root session (XDG_RUNTIME_DIR=/run/user/0,
        // XDG_CONFIG_HOME=/root/.config, ...) must not leak to the desktop user.
        let keep_term = std::env::var_os("TERM");
        for (k, _) in std::env::vars_os() {
            std::env::remove_var(k);
        }
        if let Some(t) = keep_term {
            std::env::set_var("TERM", t);
        }
        std::env::set_var("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin");
    }
    std::env::set_var("HOME", &user.home);
    std::env::set_var("USER", &user.name);
    std::env::set_var("LOGNAME", &user.name);
    std::env::set_var("SHELL", &shell);
    if login {
        let _ = std::env::set_current_dir(&user.home);
    }
    let mut cmd = Command::new(&shell);
    if let Some(c) = command {
        cmd.arg("-c").arg(c);
    } else if login {
        let base = std::path::Path::new(&shell)
            .file_name()
            .and_then(|s| s.to_str())
            .unwrap_or("sh");
        use std::os::unix::process::CommandExt as _;
        cmd.arg0(format!("-{}", base));
    }
    let err = cmd.exec();
    eprintln!("su: cannot run {}: {}", shell, err);
    std::process::exit(127);
}
