//! flarium-init -- PID 1 in Rust for FlariumOS.
//!
//! It mounts the pseudo filesystems, sets the hostname, then either:
//!   * reads /etc/inittab (KDE rootfs) and supervises respawn entries, or
//!   * runs the console demo: banner, optional autotest, interactive shells
//!     on tty1 and ttyS0.
//! Signals USR1/USR2 power off / reboot, like the old shell init.

use std::ffi::CString;
use std::fs;
use std::io::Write;
use std::os::unix::fs::PermissionsExt;
use std::os::unix::process::CommandExt;
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicI32, Ordering};
use std::time::{Duration, Instant};

const RB_AUTOBOOT: libc::c_int = 0x01234567;
const RB_POWER_OFF: libc::c_int = 0x4321fedc;

static POWER: AtomicI32 = AtomicI32::new(0);

extern "C" fn on_power_signal(sig: libc::c_int) {
    POWER.store(sig, Ordering::SeqCst);
}

fn cstr(s: &str) -> CString {
    CString::new(s).unwrap_or_else(|_| CString::new("").unwrap())
}

fn mkdir(path: &str) {
    let _ = fs::create_dir_all(path);
}

fn mount(src: &str, target: &str, fstype: &str, flags: libc::c_ulong, data: &str) {
    let s = cstr(src);
    let t = cstr(target);
    let f = cstr(fstype);
    let d = if data.is_empty() { None } else { Some(cstr(data)) };
    let dp = d.as_ref().map(|x| x.as_ptr()).unwrap_or(std::ptr::null());
    unsafe {
        libc::mount(s.as_ptr(), t.as_ptr(), f.as_ptr(), flags, dp as *const libc::c_void);
    }
}

fn mknod(path: &str, mode: u32, major: u32, minor: u32) {
    let p = cstr(path);
    unsafe {
        libc::mknod(p.as_ptr(), mode as libc::mode_t, libc::makedev(major, minor));
    }
    // mknod is subject to umask; set the requested permissions explicitly.
    let _ = fs::set_permissions(path, fs::Permissions::from_mode(mode & 0o777));
}

fn set_hostname() {
    let mut name = fs::read_to_string("/etc/hostname")
        .ok()
        .map(|s| s.trim().to_string())
        .unwrap_or_default();
    if name.is_empty() {
        name = "flarium".to_string();
    }
    let c = cstr(&name);
    unsafe {
        libc::sethostname(c.as_ptr(), name.len());
    }
}

fn mount_all() {
    mkdir("/proc");
    mkdir("/sys");
    mkdir("/dev");
    mount("proc", "/proc", "proc", 0, "");
    mount("sysfs", "/sys", "sysfs", 0, "");
    // The initramfs already moved a populated devtmpfs here in the normal
    // boot path; only mount one when /dev is empty (console demo / rescue).
    if fs::symlink_metadata("/dev/null").is_err() {
        if unsafe { libc::mount(cstr("devtmpfs").as_ptr(), cstr("/dev").as_ptr(), cstr("devtmpfs").as_ptr(), 0, std::ptr::null()) } != 0
        {
            mount("tmpfs", "/dev", "tmpfs", 0, "");
        }
    }
    // Make sure the console nodes exist even if devtmpfs did not provide them
    // (for example after the initramfs moved its /dev across switch-root).
    for (path, mode, major, minor) in [
        ("/dev/console", libc::S_IFCHR | 0o600, 5u32, 1u32),
        ("/dev/null", libc::S_IFCHR | 0o666, 1, 3),
        ("/dev/zero", libc::S_IFCHR | 0o666, 1, 5),
        ("/dev/tty", libc::S_IFCHR | 0o666, 5, 0),
        ("/dev/tty0", libc::S_IFCHR | 0o620, 4, 0),
        ("/dev/tty1", libc::S_IFCHR | 0o620, 4, 1),
        ("/dev/tty2", libc::S_IFCHR | 0o620, 4, 2),
        ("/dev/tty3", libc::S_IFCHR | 0o620, 4, 3),
        ("/dev/tty4", libc::S_IFCHR | 0o620, 4, 4),
        ("/dev/tty5", libc::S_IFCHR | 0o620, 4, 5),
        ("/dev/tty6", libc::S_IFCHR | 0o620, 4, 6),
        ("/dev/ttyS0", libc::S_IFCHR | 0o620, 4, 64),
    ] {
        if fs::symlink_metadata(path).is_err() {
            mknod(path, mode, major, minor);
        }
    }
    mkdir("/dev/pts");
    mount("devpts", "/dev/pts", "devpts", 0, "");
    mkdir("/run");
    mkdir("/tmp");
    let _ = fs::set_permissions("/tmp", fs::Permissions::from_mode(0o1777));
}

fn say(paths: &[&str], line: &str) {
    for p in paths {
        if let Ok(mut f) = fs::OpenOptions::new().write(true).open(p) {
            let _ = writeln!(f, "{}", line);
        }
    }
}

fn uts() -> (String, String) {
    unsafe {
        let mut u: libc::utsname = std::mem::zeroed();
        if libc::uname(&mut u) != 0 {
            return ("unknown".to_string(), "unknown".to_string());
        }
        let release = std::ffi::CStr::from_ptr(u.release.as_ptr()).to_string_lossy().to_string();
        let machine = std::ffi::CStr::from_ptr(u.machine.as_ptr()).to_string_lossy().to_string();
        (release, machine)
    }
}

fn hostname_now() -> String {
    let mut buf = [0u8; 256];
    unsafe {
        if libc::gethostname(buf.as_mut_ptr() as *mut libc::c_char, buf.len()) == 0 {
            let end = buf.iter().position(|&b| b == 0).unwrap_or(buf.len());
            return String::from_utf8_lossy(&buf[..end]).to_string();
        }
    }
    "flarium".to_string()
}

fn mem_mib() -> String {
    if let Ok(text) = fs::read_to_string("/proc/meminfo") {
        for line in text.lines() {
            if let Some(rest) = line.strip_prefix("MemTotal:") {
                if let Some(kb) = rest.split_whitespace().next().and_then(|v| v.parse::<u64>().ok()) {
                    return (kb / 1024).to_string();
                }
            }
        }
    }
    "0".to_string()
}

fn cmdline_words() -> Vec<String> {
    fs::read_to_string("/proc/cmdline")
        .unwrap_or_default()
        .split_whitespace()
        .map(|s| s.to_string())
        .collect()
}

fn split_command(line: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut cur = String::new();
    let mut quote: Option<char> = None;
    for ch in line.chars() {
        match ch {
            '\'' | '"' => {
                if quote == Some(ch) {
                    quote = None;
                } else if quote.is_none() {
                    quote = Some(ch);
                } else {
                    cur.push(ch);
                }
            }
            c if c.is_whitespace() && quote.is_none() => {
                if !cur.is_empty() {
                    out.push(std::mem::take(&mut cur));
                }
            }
            c => cur.push(c),
        }
    }
    if !cur.is_empty() {
        out.push(cur);
    }
    out
}

fn spawn_program(argv: &[String], new_session: bool, tty: Option<String>) -> std::io::Result<Child> {
    let mut cmd = Command::new(&argv[0]);
    cmd.args(&argv[1..]);
    cmd.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
    unsafe {
        cmd.pre_exec(move || {
            if new_session {
                libc::setsid();
            }
            if let Some(ref t) = tty {
                let c = cstr(t);
                let fd = libc::open(c.as_ptr(), libc::O_RDWR);
                if fd >= 0 {
                    libc::ioctl(fd, libc::TIOCSCTTY, 0);
                    libc::dup2(fd, 0);
                    libc::dup2(fd, 1);
                    libc::dup2(fd, 2);
                    if fd > 2 {
                        libc::close(fd);
                    }
                }
            }
            Ok(())
        });
    }
    cmd.spawn()
}

struct Respwn {
    _id: String,
    argv: Vec<String>,
    tty: Option<String>,
    child: Option<Child>,
    started: Instant,
    delay_until: Option<Instant>,
}

fn run_one(argv: &[String]) -> Option<i32> {
    match spawn_program(argv, false, None) {
        Ok(mut c) => c.wait().ok().and_then(|s| s.code()),
        Err(e) => {
            eprintln!("flarium-init: cannot run {}: {}", argv.join(" "), e);
            None
        }
    }
}

fn do_reboot(cmd: libc::c_int) {
    unsafe {
        libc::sync();
        libc::reboot(cmd);
    }
}

fn shutdown_all(respawns: &mut Vec<Respwn>, shutdown_cmds: &[Vec<String>]) {
    for argv in shutdown_cmds {
        run_one(argv);
    }
    for r in respawns.iter() {
        if let Some(c) = r.child.as_ref() {
            unsafe {
                libc::kill(c.id() as libc::pid_t, libc::SIGTERM);
            }
        }
    }
    std::thread::sleep(Duration::from_millis(300));
    unsafe {
        libc::sync();
    }
}

fn run_inittab() {
    let text = fs::read_to_string("/etc/inittab").unwrap_or_default();
    let mut boot_cmds: Vec<Vec<String>> = Vec::new();
    let mut respawns: Vec<Respwn> = Vec::new();
    let mut shutdown_cmds: Vec<Vec<String>> = Vec::new();
    for line in text.lines() {
        let line = line.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let parts: Vec<&str> = line.splitn(4, ':').collect();
        if parts.len() < 4 {
            continue;
        }
        let action = parts[2].trim();
        let process = parts[3].trim();
        if process.is_empty() || process.contains("/sbin/openrc") {
            continue;
        }
        let argv = split_command(process);
        if argv.is_empty() {
            continue;
        }
        if argv[0] == "/sbin/getty" || argv[0] == "getty" {
            // getty -L 115200 ttyS0 vt100: keep the tty name for the session.
        }
        let tty = if action == "respawn" {
            // An inittab id that is a tty name is the controlling terminal.
            if parts[0].starts_with("tty") {
                Some(format!("/dev/{}", parts[0]))
            } else {
                None
            }
        } else {
            None
        };
        match action {
            "sysinit" | "wait" | "once" | "boot" => boot_cmds.push(argv),
            "respawn" => respawns.push(Respwn {
                _id: parts[0].to_string(),
                argv,
                tty,
                child: None,
                started: Instant::now(),
                delay_until: None,
            }),
            "shutdown" | "reboot" => shutdown_cmds.push(argv),
            _ => {
                let _ = argv;
            }
        }
    }
    // Run boot actions in file order (sysinit, then wait/once).
    for argv in &boot_cmds {
        let _ = run_one(argv);
        if POWER.load(Ordering::SeqCst) != 0 {
            break;
        }
    }
    if POWER.load(Ordering::SeqCst) != 0 {
        let sig = POWER.load(Ordering::SeqCst);
        shutdown_all(&mut respawns, &shutdown_cmds);
        do_reboot(if sig == libc::SIGUSR2 { RB_AUTOBOOT } else { RB_POWER_OFF });
    }
    // Start every respawn entry.
    for r in respawns.iter_mut() {
        match spawn_program(&r.argv, true, r.tty.clone()) {
            Ok(c) => {
                r.child = Some(c);
                r.started = Instant::now();
                r.delay_until = None;
            }
            Err(e) => {
                eprintln!("flarium-init: respawn {}: {}", r.argv.join(" "), e);
                r.started = Instant::now();
                r.delay_until = Some(Instant::now() + Duration::from_secs(1));
            }
        }
    }
    loop {
        let sig = POWER.load(Ordering::SeqCst);
        if sig != 0 {
            shutdown_all(&mut respawns, &shutdown_cmds);
            do_reboot(if sig == libc::SIGUSR2 { RB_AUTOBOOT } else { RB_POWER_OFF });
        }
        // Reap any child.
        loop {
            let mut status = 0;
            let pid = unsafe { libc::waitpid(-1, &mut status, libc::WNOHANG) };
            if pid <= 0 {
                break;
            }
            for r in respawns.iter_mut() {
                if let Some(c) = r.child.as_ref() {
                    if c.id() as i32 == pid {
                        r.child = None;
                        // BusyBox init slows down a crash loop: wait a second
                        // if the child lived less than a second.
                        if r.started.elapsed() < Duration::from_secs(1) {
                            r.delay_until = Some(Instant::now() + Duration::from_secs(1));
                        }
                    }
                }
            }
        }
        // Restart respawn entries whose child is gone.
        for r in respawns.iter_mut() {
            if r.child.is_none() {
                let wait = r.delay_until.map(|t| t > Instant::now()).unwrap_or(false);
                if wait {
                    continue;
                }
                r.delay_until = None;
                match spawn_program(&r.argv, true, r.tty.clone()) {
                    Ok(c) => {
                        r.child = Some(c);
                        r.started = Instant::now();
                    }
                    Err(e) => {
                        eprintln!("flarium-init: respawn {}: {}", r.argv.join(" "), e);
                        r.started = Instant::now();
                        r.delay_until = Some(Instant::now() + Duration::from_secs(1));
                    }
                }
            }
        }
        std::thread::sleep(Duration::from_millis(100));
    }
}

fn run_console() {
    let (release, machine) = uts();
    let host = hostname_now();
    let mut paths: Vec<&str> = Vec::new();
    for p in ["/dev/tty1", "/dev/ttyS0"] {
        if std::path::Path::new(p).exists() {
            paths.push(p);
        }
    }
    if paths.is_empty() {
        paths.push("/dev/console");
    }
    // Clear the video console like the old script did.
    if let Ok(mut f) = fs::OpenOptions::new().write(true).open("/dev/tty1") {
        let _ = write!(f, "\x1b[2J\x1b[H");
    }
    if let Ok(motd) = fs::read_to_string("/etc/motd") {
        for line in motd.lines() {
            say(&paths, line);
        }
    }
    say(&paths, "");
    say(&paths, &format!("  kernel ..... {} ({})", release, machine));
    say(&paths, &format!("  hostname ... {}", host));
    say(&paths, &format!("  memory ..... {} MiB", mem_mib()));
    say(&paths, &format!("  userland ... {}", flarium_userland::version_line("flarium-init")));
    say(&paths, &format!("  shell ...... brush (Rust) / coreutils (uutils, Rust)"));
    say(&paths, "");

    let autotest = cmdline_words().iter().any(|w| w == "flarium.autotest=1");
    if autotest {
        let argv = vec!["/usr/lib/flarium/selftest".to_string()];
        let _ = spawn_program(&argv, true, None).map(|mut c| c.wait());
        do_reboot(RB_POWER_OFF);
        return;
    }

    let mut respawns: Vec<Respwn> = Vec::new();
    for tty in ["/dev/tty1", "/dev/ttyS0"] {
        if std::path::Path::new(tty).exists() {
            respawns.push(Respwn {
                _id: tty.to_string(),
                argv: vec!["/bin/sh".to_string()],
                tty: Some(tty.to_string()),
                child: None,
                started: Instant::now(),
                delay_until: None,
            });
        }
    }
    for r in respawns.iter_mut() {
        if let Ok(c) = spawn_program(&r.argv, true, r.tty.clone()) {
            r.child = Some(c);
            r.started = Instant::now();
        }
    }
    loop {
        let sig = POWER.load(Ordering::SeqCst);
        if sig != 0 {
            for r in respawns.iter() {
                if let Some(c) = r.child.as_ref() {
                    unsafe {
                        libc::kill(c.id() as libc::pid_t, libc::SIGTERM);
                    }
                }
            }
            do_reboot(if sig == libc::SIGUSR2 { RB_AUTOBOOT } else { RB_POWER_OFF });
        }
        loop {
            let mut status = 0;
            let pid = unsafe { libc::waitpid(-1, &mut status, libc::WNOHANG) };
            if pid <= 0 {
                break;
            }
            for r in respawns.iter_mut() {
                if let Some(c) = r.child.as_ref() {
                    if c.id() as i32 == pid {
                        r.child = None;
                        r.delay_until = Some(Instant::now() + Duration::from_millis(200));
                    }
                }
            }
        }
        for r in respawns.iter_mut() {
            if r.child.is_none() {
                if r.delay_until.map(|t| t > Instant::now()).unwrap_or(false) {
                    continue;
                }
                r.delay_until = None;
                if let Ok(c) = spawn_program(&r.argv, true, r.tty.clone()) {
                    r.child = Some(c);
                    r.started = Instant::now();
                }
            }
        }
        std::thread::sleep(Duration::from_millis(100));
    }
}

fn main() {
    if std::env::args().any(|a| a == "--version" || a == "-v") {
        println!("{}", flarium_userland::version_line("flarium-init"));
        return;
    }
    unsafe {
        libc::umask(0o022);
        libc::signal(libc::SIGUSR1, on_power_signal as libc::sighandler_t);
        libc::signal(libc::SIGUSR2, on_power_signal as libc::sighandler_t);
    }
    std::env::set_var("PATH", "/bin:/sbin:/usr/bin:/usr/sbin:/usr/local/bin:/usr/local/sbin");
    // Brush rejects ENV/BASH_ENV for non-interactive scripts until it supports
    // them, so do not put them in the inherited environment.
    mount_all();
    set_hostname();
    let inittab = fs::read_to_string("/etc/inittab")
        .map(|t| t.lines().any(|l| !l.trim().is_empty() && !l.trim_start().starts_with('#')))
        .unwrap_or(false);
    let mut log_paths: Vec<&str> = Vec::new();
    if std::path::Path::new("/dev/ttyS0").exists() {
        log_paths.push("/dev/ttyS0");
    } else if inittab {
        log_paths.push("/dev/console");
    }
    say(
        &log_paths,
        &format!(
            "FLARIUM-INIT: {} PID 1 (Rust), inittab={}",
            flarium_userland::version_line("flarium-init"),
            if inittab { "yes" } else { "no" }
        ),
    );
    if inittab {
        run_inittab();
    } else {
        run_console();
    }
}
