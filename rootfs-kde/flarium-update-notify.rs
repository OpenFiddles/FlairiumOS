// flarium-update-notify.rs -- update notification for FlairiumOS (issue #43).
//
// FlairiumOS has no cron, no OpenRC and no systemd, and a normal user cannot
// run `flarium-update check` because apk and AirCake need root to refresh their
// indexes (issue #25). This one std-only Rust program has both halves:
//
//   flarium-update-notify check     run `flarium-update check` as root, parse
//                                   the two counts and leave a world-readable
//                                   result file (default
//                                   /run/flarium/update-notify.state)
//   flarium-update-notify daemon    run that check now, then every interval
//                                   (default 6 hours); this is what
//                                   flarium-session starts at login, so the
//                                   periodic check has a real home
//   flarium-update-notify watch     run inside the desktop user's session:
//                                   read the root result file and show one
//                                   Plasma notification only when a completed
//                                   check found updates; clicking it opens
//                                   Software Update (flarium-update.desktop)
//
// The notification names both counts. A quiet result (zero updates) shows
// nothing. A failed or offline check leaves STATUS=error and also shows
// nothing: the watcher never puts an error on the screen. The watcher exits
// after its one notification; the root daemon keeps the result file current.
//
// No crates: builds with a bare rustc, offline, musl-friendly, like
// flarium-install.rs. The paths and commands can be pointed elsewhere for
// tests (FLARIUM_UPDATE_NOTIFY_STATE, FLARIUM_UPDATE_CMD,
// FLARIUM_UPDATE_NOTIFY_PIDFILE, FLARIUM_UPDATE_NOTIFY_INTERVAL,
// FLARIUM_UPDATE_NOTIFY_OPEN_CMD).
use std::env;
use std::fs;
use std::io::{Read, Write};
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

const DEFAULT_STATE: &str = "/run/flarium/update-notify.state";
const DEFAULT_UPDATE_CMD: &str = "/usr/local/bin/flarium-update";
const DEFAULT_PIDFILE: &str = "/run/flarium/update-notify.pid";
const DEFAULT_INTERVAL_SECS: u64 = 6 * 60 * 60;
const DEFAULT_CHECK_TIMEOUT_SECS: u64 = 180;
const NOTIFY_RETRY_SECS: u64 = 90;
const DESKTOP_FILE: &str = "/usr/share/applications/flarium-update.desktop";

fn logln(msg: &str) {
    println!("update-notify: {msg}");
    let _ = std::io::stdout().flush();
}

fn env_path(name: &str, default: &str) -> PathBuf {
    match env::var_os(name) {
        Some(v) if !v.is_empty() => PathBuf::from(v),
        _ => PathBuf::from(default),
    }
}

fn state_path() -> PathBuf {
    env_path("FLARIUM_UPDATE_NOTIFY_STATE", DEFAULT_STATE)
}

fn update_cmd() -> String {
    match env::var("FLARIUM_UPDATE_CMD") {
        Ok(v) if !v.is_empty() => v,
        _ => DEFAULT_UPDATE_CMD.to_string(),
    }
}

fn timeout_secs() -> u64 {
    env::var("FLARIUM_UPDATE_NOTIFY_TIMEOUT")
        .ok()
        .and_then(|s| s.parse::<u64>().ok())
        .filter(|n| *n > 0)
        .unwrap_or(DEFAULT_CHECK_TIMEOUT_SECS)
}

fn interval_secs() -> u64 {
    env::var("FLARIUM_UPDATE_NOTIFY_INTERVAL")
        .ok()
        .and_then(|s| s.parse::<u64>().ok())
        .filter(|n| *n > 0)
        .unwrap_or(DEFAULT_INTERVAL_SECS)
}

fn one_line(text: &str, max: usize) -> String {
    let flat: String = text
        .chars()
        .map(|c| if c == '\n' || c == '\r' || c == '\t' { ' ' } else { c })
        .collect();
    let flat = flat.trim();
    let mut out: String = flat.chars().take(max).collect();
    if flat.chars().count() > max {
        out.push_str("...");
    }
    out
}

#[derive(Clone, Debug, PartialEq)]
struct Check {
    ok: bool,
    apk: u32,
    aircake: u32,
    reason: String,
}

impl Check {
    fn error(reason: String) -> Check {
        Check { ok: false, apk: 0, aircake: 0, reason: one_line(&reason, 240) }
    }
}

#[derive(Clone, Debug, PartialEq)]
struct State {
    status: String,
    apk: u32,
    aircake: u32,
    reason: String,
    checked_at: String,
}

// Parse the human report `flarium-update check` prints. The two section
// headers are its stable contract; inside them the count lines are the same
// ones a person reads. Anything that is not a completed check -- a permission
// message, an offline skip, a missing tool, an unknown shape -- becomes an
// error result and therefore stays quiet.
fn parse_check_output(output: &str) -> Check {
    let apk_marker = "Alpine base system (apk):";
    let aircake_marker = "FlairiumOS packages (AirCake):";
    let apk_at = match output.find(apk_marker) {
        Some(i) => i + apk_marker.len(),
        None => return Check::error("the updater output had no Alpine base (apk) section".to_string()),
    };
    let aircake_at = match output.find(aircake_marker) {
        Some(i) => i + aircake_marker.len(),
        None => return Check::error("the updater output had no AirCake section".to_string()),
    };
    if aircake_at < apk_at {
        return Check::error("the updater output put the AirCake section before the apk section".to_string());
    }
    let apk_section = &output[apk_at..aircake_at];
    let aircake_section = &output[aircake_at..];

    let apk_lines: Vec<&str> = apk_section.lines().map(|l| l.trim()).filter(|l| !l.is_empty()).collect();
    for line in &apk_lines {
        if line.contains("not checked:")
            || line.contains("could not reach")
            || line.contains("apk not found")
        {
            return Check::error(format!("apk: {line}"));
        }
    }
    let mut apk_count: Option<u32> = None;
    for line in &apk_lines {
        if line.contains("package(s) can be upgraded") {
            let n = line
                .split_whitespace()
                .find_map(|word| word.parse::<u32>().ok());
            match n {
                Some(n) => apk_count = Some(n),
                None => return Check::error(format!("apk: could not read the count from '{line}'")),
            }
            break;
        }
        if *line == "up to date" || line.ends_with(" up to date") {
            apk_count = Some(0);
            break;
        }
    }
    let apk = match apk_count {
        Some(n) => n,
        None => return Check::error("apk: the output did not say whether packages can be upgraded".to_string()),
    };

    let aircake_lines: Vec<&str> = aircake_section.lines().map(|l| l.trim()).filter(|l| !l.is_empty()).collect();
    for line in &aircake_lines {
        if line.contains("not checked:")
            || line.contains("could not check")
            || line.contains("aircake not found")
        {
            return Check::error(format!("aircake: {line}"));
        }
    }
    let aircake = if aircake_lines.iter().any(|l| l.contains("Everything is up to date.")) {
        0
    } else {
        let n = aircake_lines.iter().filter(|l| l.contains(" -> ")).count();
        if n == 0 {
            return Check::error("aircake: the output did not say whether packages are outdated".to_string());
        }
        n as u32
    };

    Check { ok: true, apk, aircake, reason: String::new() }
}

fn run_updater_check() -> Check {
    let cmd = update_cmd();
    let mut child = match Command::new(&cmd)
        .arg("check")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
    {
        Ok(c) => c,
        Err(e) => return Check::error(format!("cannot run {cmd} check: {e}")),
    };
    let mut out_pipe = match child.stdout.take() {
        Some(p) => p,
        None => return Check::error("cannot read flarium-update stdout".to_string()),
    };
    let mut err_pipe = match child.stderr.take() {
        Some(p) => p,
        None => return Check::error("cannot read flarium-update stderr".to_string()),
    };
    let out_thread = thread::spawn(move || {
        let mut text = String::new();
        let _ = out_pipe.read_to_string(&mut text);
        text
    });
    let err_thread = thread::spawn(move || {
        let mut text = String::new();
        let _ = err_pipe.read_to_string(&mut text);
        text
    });
    let limit = Duration::from_secs(timeout_secs());
    let started = Instant::now();
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break Some(status),
            Ok(None) => {
                if started.elapsed() >= limit {
                    let _ = child.kill();
                    let _ = child.wait();
                    break None;
                }
                thread::sleep(Duration::from_millis(100));
            }
            Err(e) => {
                let _ = child.kill();
                let _ = child.wait();
                return Check::error(format!("waiting for {cmd} check failed: {e}"));
            }
        }
    };
    let stdout = out_thread.join().unwrap_or_default();
    let stderr = err_thread.join().unwrap_or_default();
    let status = match status {
        Some(s) => s,
        None => return Check::error(format!("{cmd} check timed out after {}s", timeout_secs())),
    };
    if !status.success() {
        let detail = if !stderr.trim().is_empty() { stderr } else { stdout };
        return Check::error(format!(
            "{cmd} check exited {}: {}",
            status.code().unwrap_or(-1),
            one_line(&detail, 180)
        ));
    }
    parse_check_output(&stdout)
}

fn write_state(path: &Path, check: &Check) {
    if let Some(parent) = path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let ts = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    let content = format!(
        "STATUS={}\nAPK={}\nAIRCAKE={}\nREASON={}\nCHECKED_AT={}\n",
        if check.ok { "ok" } else { "error" },
        check.apk,
        check.aircake,
        one_line(&check.reason, 240),
        ts
    );
    let name = path
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("update-notify.state");
    let tmp = path.with_file_name(format!(".{name}.tmp.{}", std::process::id()));
    let write = fs::write(&tmp, content)
        .and_then(|_| fs::set_permissions(&tmp, fs::Permissions::from_mode(0o644)))
        .and_then(|_| fs::rename(&tmp, path));
    if write.is_err() {
        let _ = fs::remove_file(&tmp);
    }
}

fn read_state(path: &Path) -> Option<State> {
    let text = fs::read_to_string(path).ok()?;
    let mut status = String::new();
    let mut apk = 0u32;
    let mut aircake = 0u32;
    let mut reason = String::new();
    let mut checked_at = String::new();
    for line in text.lines() {
        if let Some((key, value)) = line.split_once('=') {
            match key.trim() {
                "STATUS" => status = value.trim().to_string(),
                "APK" => apk = value.trim().parse().unwrap_or(0),
                "AIRCAKE" => aircake = value.trim().parse().unwrap_or(0),
                "REASON" => reason = value.trim().to_string(),
                "CHECKED_AT" => checked_at = value.trim().to_string(),
                _ => {}
            }
        }
    }
    if status != "ok" && status != "error" {
        return None;
    }
    Some(State { status, apk, aircake, reason, checked_at })
}

fn report_check(check: &Check) {
    if check.ok {
        logln(&format!("check: status=ok apk={} aircake={}", check.apk, check.aircake));
    } else {
        logln(&format!("check: status=error apk=0 aircake=0 reason={}", one_line(&check.reason, 240)));
    }
}

fn cmd_check() {
    let check = run_updater_check();
    write_state(&state_path(), &check);
    report_check(&check);
}

fn other_daemon(pidfile: &Path) -> Option<u32> {
    let text = fs::read_to_string(pidfile).ok()?;
    let pid: u32 = text.trim().parse().ok()?;
    if pid == std::process::id() {
        return None;
    }
    let raw = fs::read(format!("/proc/{pid}/cmdline")).ok()?;
    let cmdline = String::from_utf8_lossy(&raw);
    if cmdline.contains("flarium-update-notify") {
        Some(pid)
    } else {
        None
    }
}

fn cmd_daemon() {
    let pidfile = env_path("FLARIUM_UPDATE_NOTIFY_PIDFILE", DEFAULT_PIDFILE);
    if let Some(pid) = other_daemon(&pidfile) {
        logln(&format!("daemon: already running as pid {pid}; not starting another"));
        return;
    }
    if let Some(parent) = pidfile.parent() {
        let _ = fs::create_dir_all(parent);
    }
    if let Err(e) = fs::write(&pidfile, format!("{}\n", std::process::id())) {
        logln(&format!("daemon: cannot write pid file {}: {e}", pidfile.display()));
    }
    let state = state_path();
    let interval = interval_secs();
    logln(&format!(
        "daemon: started pid={} interval={}s state={}",
        std::process::id(),
        interval,
        state.display()
    ));
    loop {
        let check = run_updater_check();
        write_state(&state, &check);
        report_check(&check);
        thread::sleep(Duration::from_secs(interval));
    }
}

enum NotifyResult {
    Action(String),
    Closed,
    Failed(String),
}

fn show_notification(state: &State) -> NotifyResult {
    let apk_label = if state.apk == 1 { "apk update" } else { "apk updates" };
    let aircake_label = if state.aircake == 1 { "AirCake update" } else { "AirCake updates" };
    let title = "FlairiumOS updates available";
    let body = format!(
        "{} {} and {} {} are available. Click to open Software Update.",
        state.apk, apk_label, state.aircake, aircake_label
    );
    let output = Command::new("notify-send")
        .args([
            "-a",
            "FlairiumOS",
            "-i",
            "system-software-update",
            "-u",
            "normal",
            "-t",
            "30000",
            "--action=default=Open Software Update",
            "--wait",
            title,
            &body,
        ])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .output();
    match output {
        Err(e) => NotifyResult::Failed(format!("cannot run notify-send: {e}")),
        Ok(out) => {
            let stdout = String::from_utf8_lossy(&out.stdout);
            let stderr = String::from_utf8_lossy(&out.stderr);
            if out.status.success() {
                let action = stdout.trim().lines().next().unwrap_or("").trim().to_string();
                if action.is_empty() {
                    NotifyResult::Closed
                } else {
                    NotifyResult::Action(action)
                }
            } else {
                NotifyResult::Failed(format!(
                    "notify-send exited {}: {}",
                    out.status.code().unwrap_or(-1),
                    one_line(&stderr, 200)
                ))
            }
        }
    }
}

fn open_software_update() {
    if let Ok(cmd) = env::var("FLARIUM_UPDATE_NOTIFY_OPEN_CMD") {
        if !cmd.is_empty() {
            match Command::new(&cmd).status() {
                Ok(s) if s.success() => logln(&format!("opened Software Update with {cmd}")),
                Ok(s) => logln(&format!("Software Update command {cmd} exited {}", s.code().unwrap_or(-1))),
                Err(e) => logln(&format!("could not run Software Update command {cmd}: {e}")),
            }
            return;
        }
    }
    match Command::new("kioclient")
        .args(["exec", DESKTOP_FILE])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
    {
        Ok(status) if status.success() => {
            logln(&format!("opened Software Update: kioclient exec {DESKTOP_FILE}"));
            return;
        }
        Ok(status) => logln(&format!(
            "kioclient exec {DESKTOP_FILE} exited {}; trying konsole",
            status.code().unwrap_or(-1)
        )),
        Err(e) => logln(&format!("kioclient not usable ({e}); trying konsole")),
    }
    match Command::new("konsole")
        .args(["-e", "/usr/local/bin/flarium-update"])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
    {
        Ok(_) => logln("opened Software Update: konsole -e /usr/local/bin/flarium-update"),
        Err(e) => logln(&format!("could not open Software Update: {e}")),
    }
}

fn cmd_watch() {
    let path = state_path();
    let mut last_logged = String::new();
    loop {
        if let Some(state) = read_state(&path) {
            if state.status == "ok" && (state.apk > 0 || state.aircake > 0) {
                logln(&format!(
                    "updates available: apk={} aircake={} (from {})",
                    state.apk,
                    state.aircake,
                    path.display()
                ));
                let mut attempts: u64 = 0;
                loop {
                    attempts += 1;
                    match show_notification(&state) {
                        NotifyResult::Action(action) => {
                            logln(&format!("notification action '{action}' received"));
                            open_software_update();
                            return;
                        }
                        NotifyResult::Closed => {
                            logln("notification closed");
                            return;
                        }
                        NotifyResult::Failed(why) => {
                            if attempts == 1 {
                                logln(&format!("notification not available yet: {why}"));
                            }
                            if attempts * 2 >= NOTIFY_RETRY_SECS {
                                logln("notification service unavailable; staying quiet");
                                return;
                            }
                            thread::sleep(Duration::from_secs(2));
                        }
                    }
                }
            }
            let signature = format!("{}|{}|{}|{}", state.status, state.apk, state.aircake, state.reason);
            if signature != last_logged {
                if state.status == "ok" {
                    logln("no updates (apk=0 aircake=0); nothing shown");
                } else {
                    logln(&format!(
                        "check failed ({}); staying quiet",
                        if state.reason.is_empty() { "unknown reason".to_string() } else { state.reason.clone() }
                    ));
                }
                last_logged = signature;
            }
        }
        thread::sleep(Duration::from_millis(1000));
    }
}

fn usage() {
    println!(
        "flarium-update-notify -- update notification for FlairiumOS\n\n\
         usage: flarium-update-notify check     root: run flarium-update check and write the result file\n\
         \x20      flarium-update-notify daemon    root: check now and periodically (started by flarium-session)\n\
         \x20      flarium-update-notify watch     desktop user: show one notification when updates exist\n\n\
         environment:\n\
         \x20 FLARIUM_UPDATE_NOTIFY_STATE      result file (default {DEFAULT_STATE})\n\
         \x20 FLARIUM_UPDATE_CMD               updater (default {DEFAULT_UPDATE_CMD})\n\
         \x20 FLARIUM_UPDATE_NOTIFY_INTERVAL   daemon seconds between checks (default {DEFAULT_INTERVAL_SECS})\n\
         \x20 FLARIUM_UPDATE_NOTIFY_PIDFILE    daemon pid file (default {DEFAULT_PIDFILE})\n\
         \x20 FLARIUM_UPDATE_NOTIFY_OPEN_CMD   command to open Software Update (tests only)"
    );
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    let arg = args.first().map(|s| s.as_str()).unwrap_or("");
    match arg {
        "check" => cmd_check(),
        "daemon" => cmd_daemon(),
        "watch" => cmd_watch(),
        "-h" | "--help" | "help" => usage(),
        "" => {
            usage();
            std::process::exit(2);
        }
        other => {
            eprintln!("flarium-update-notify: unknown command '{other}'");
            usage();
            std::process::exit(2);
        }
    }
}
