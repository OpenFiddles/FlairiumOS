fn usage() {
    println!("flarium-settings {VERSION} -- Flair Settings\n\
usage: flarium-settings [--window]\n\
       flarium-settings show [--json]\n\
       flarium-settings appearance [ember|breeze] [--json]\n\
       flarium-settings night [on|off] [--json]\n\
       flarium-settings battery-saver [on|off] [--json]\n\
       flarium-settings motion [full|reduced] [--json]\n\
       flarium-settings nudges [on|quiet] [--json]\n\
       flarium-settings quiet-hours [off|HH:MM-HH:MM] [--json] [--at HH:MM]\n\
       flarium-settings text-size [100|125|150] [--json] [--dry-run]\n\
       flarium-settings cursor-size [24|32|48] [--json] [--dry-run]\n\
       flarium-settings clock [12|24] [--json] [--dry-run]\n\
       flarium-settings charge-limit [80|100] [--json] [--dry-run]\n\
       flarium-settings usb-power [--json]\n\
       flarium-settings ports [--json]\n\
       flarium-settings watchdog [--json]\n\
       flarium-settings tpm [--json]\n\
       flarium-settings support-card [--json]\n\
       flarium-settings update\n\
       flarium-settings --version");
}

fn json_escape(s: &str) -> String {
    let mut out = String::from("\"");
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""), '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"), '\r' => out.push_str("\\r"), '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"'); out
}

fn json_field(raw: &str, key: &str) -> Option<String> {
    let needle = format!("\"{}\"", key);
    let mut rest = raw.find(&needle)? + needle.len();
    let b = raw.as_bytes();
    while rest < b.len() && (b[rest] == b' ' || b[rest] == b':' || b[rest] == b'\t') { rest += 1; }
    if rest >= b.len() || b[rest] != b'"' { return None; }
    rest += 1;
    let mut out = String::new();
    let mut chars = raw[rest..].chars();
    while let Some(c) = chars.next() {
        match c {
            '"' => return Some(out),
            '\\' => match chars.next()? {
                'n' => out.push('\n'), 'r' => out.push('\r'), 't' => out.push('\t'),
                '"' => out.push('"'), '\\' => out.push('\\'), '/' => out.push('/'),
                other => out.push(other),
            },
            c => out.push(c),
        }
    }
    Some(out)
}

fn qml_path() -> Option<PathBuf> {
    if let Ok(p) = env::var("FLARIUM_SETTINGS_QML") {
        let p = PathBuf::from(p);
        if p.is_file() { return Some(p); }
    }
    for p in ["/usr/local/share/flarium/flarium-settings.qml", "/usr/share/flarium/flarium-settings.qml"] {
        let p = PathBuf::from(p);
        if p.is_file() { return Some(p); }
    }
    let local = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("qml/main.qml");
    if local.is_file() { Some(local) } else { None }
}

fn autotest_on() -> bool {
    env::var("FLARIUM_SETTINGS_AUTOTEST").map(|v| v == "1").unwrap_or(false)
}

fn autotest_delay(key: &str, default: u64) -> u64 {
    env::var(key).ok().and_then(|v| v.parse::<u64>().ok()).unwrap_or(default)
}

fn data_json(port: u16, token: &str) -> String {
    let profile = read_key(&setup_conf(), "DESKTOP_PROFILE").unwrap_or_else(|| "full".into());
    let auto = autotest_on();
    format!(
        "{{\"appearance\":{},\"night\":{},\"batterySaver\":{},\"motion\":{},\"nudges\":{},\"quietHours\":{},\"textSize\":{},\"cursorSize\":{},\"clock\":{},\"chargeLimit\":{},\"usbPower\":{},\"makerPorts\":{},\"profile\":{},\"about\":{},\"wallpaper\":{},\
\"bridgePort\":{},\"bridgeToken\":{},\"autotest\":{},\"autotestAction\":{},\"autotestValue\":{},\
\"autotestAction2\":{},\"autotestValue2\":{},\"autotestDelay\":{},\"autotestStepDelay\":{}}}",
        json_escape(&appearance()), json_escape(&night()), json_escape(&battery_saver()),
        json_escape(&motion_setting()), json_escape(&nudges_setting()),
        json_escape(&quiet_hours_window()),
        json_escape(&text_size_support()), json_escape(&cursor_size_support()),
        json_escape(&clock_support()), json_escape(&charge_limit_support()),
        json_escape(&usb_power_text()), json_escape(&ports_text()),
        json_escape(&profile), json_escape(&about_text()),
        json_escape(&wallpaper_path().map(|p| p.display().to_string()).unwrap_or_default()),
        port, json_escape(token),
        if auto { "true" } else { "false" },
        json_escape(&env::var("FLARIUM_SETTINGS_AUTOTEST_ACTION").unwrap_or_default()),
        json_escape(&env::var("FLARIUM_SETTINGS_AUTOTEST_VALUE").unwrap_or_default()),
        json_escape(&env::var("FLARIUM_SETTINGS_AUTOTEST_ACTION2").unwrap_or_default()),
        json_escape(&env::var("FLARIUM_SETTINGS_AUTOTEST_VALUE2").unwrap_or_default()),
        autotest_delay("FLARIUM_SETTINGS_AUTOTEST_DELAY_MS", 1200),
        autotest_delay("FLARIUM_SETTINGS_AUTOTEST_STEP_DELAY_MS", 5000),
    )
}

fn run_capture(bin: &str, args: &[&str]) -> (bool, String) {
    match Command::new(bin).args(args).output() {
        Ok(out) => {
            let mut msg = tool_output(&out);
            if msg.is_empty() {
                msg = if out.status.success() {
                    format!("{bin} finished.")
                } else {
                    format!("{bin} failed with exit {}.", out.status.code().unwrap_or(1))
                };
            }
            (out.status.success(), msg)
        }
        Err(e) => (false, format!("Cannot run {bin}: {e}")),
    }
}

// One action from the window. Returns the JSON the QML shows, with freshly
// re-read values so the window can refresh what it displays.
fn action_response(raw: &str) -> String {
    let action = json_field(raw, "action").unwrap_or_default();
    let value = json_field(raw, "value").unwrap_or_default();
    let (ok, message) = match action.as_str() {
        "appearance" => match set_appearance(&value) {
            Ok(m) => (true, m),
            Err(e) => (false, format!("Appearance change to '{value}' failed: {e}")),
        },
        "night" => match set_night(&value) {
            Ok(m) => (true, m),
            Err(e) => (false, format!("Night colour change to '{value}' failed: {e}")),
        },
        "battery-saver" => match set_battery_saver(&value) {
            Ok(m) => (true, m),
            Err(e) => (false, format!("Battery-saver change to '{value}' failed: {e}")),
        },
        "motion" => match set_motion(&value) {
            Ok(m) => (true, m),
            Err(e) => (false, format!("Motion change to '{value}' failed: {e}")),
        },
        "nudges" => match set_nudges(&value) {
            Ok(m) => (true, m),
            Err(e) => (false, format!("Update nudges change to '{value}' failed: {e}")),
        },
        "quiet-hours" => match set_quiet_hours(&value) {
            Ok(m) => (true, m),
            Err(e) => (false, format!("Quiet hours change to '{value}' failed: {e}")),
        },
        "text-size" => match set_text_size(&value, false) {
            Ok(out) => (true, out.message),
            Err(e) => (false, format!("Text size change to '{value}' failed: {e}")),
        },
        "cursor-size" => match set_cursor_size(&value, false) {
            Ok(out) => (true, out.message),
            Err(e) => (false, format!("Cursor size change to '{value}' failed: {e}")),
        },
        "clock" => match set_clock(&value, false) {
            Ok(out) => (true, out.message),
            Err(e) => (false, format!("Clock change to '{value}' failed: {e}")),
        },
        "charge-limit" => match set_charge_limit(&value, false) {
            Ok(out) => (true, out.message),
            Err(e) => (false, format!("Charge limit change to '{value}' failed: {e}")),
        },
        "updates" => run_capture("flarium-update", &["check"]),
        "wallpaper" => match wallpaper_path() {
            Some(path) => run_capture("plasma-apply-wallpaperimage", &[&path.display().to_string()]),
            None => (false, "Flairium wallpaper is not installed.".into()),
        },
        "mode" => run_capture("flarium-mode", &[]),
        "system-settings" => run_capture("systemsettings", &[]),
        "about" => (true, about_text()),
        "usb-power" => (true, "USB power refreshed (read-only, nothing changed).".into()),
        "ports" => match maker_ports() {
            Some(_) => (true, "Maker ports refreshed (read-only, nothing was opened).".into()),
            None => (false, "Cannot read the device directory, so Settings cannot tell which maker ports exist.".into()),
        },
        "refresh" => (true, "Values refreshed from disk.".into()),
        other => (false, format!("Unknown action: {other}")),
    };
    let profile = read_key(&setup_conf(), "DESKTOP_PROFILE").unwrap_or_else(|| "full".into());
    let mut message = message;
    if message.len() > 8000 { message.truncate(8000); }
    format!(
        "{{\"ok\":{},\"message\":{},\"appearance\":{},\"night\":{},\"batterySaver\":{},\"motion\":{},\"nudges\":{},\"quietHours\":{},\"textSize\":{},\"cursorSize\":{},\"clock\":{},\"chargeLimit\":{},\"usbPower\":{},\"makerPorts\":{},\"profile\":{},\"about\":{},\"wallpaper\":{}}}",
        if ok { "true" } else { "false" },
        json_escape(&message),
        json_escape(&appearance()),
        json_escape(&night()),
        json_escape(&battery_saver()),
        json_escape(&motion_setting()),
        json_escape(&nudges_setting()),
        json_escape(&quiet_hours_window()),
        json_escape(&text_size_support()),
        json_escape(&cursor_size_support()),
        json_escape(&clock_support()), json_escape(&charge_limit_support()),
        json_escape(&usb_power_text()),
        json_escape(&ports_text()),
        json_escape(&profile),
        json_escape(&about_text()),
        json_escape(&wallpaper_path().map(|p| p.display().to_string()).unwrap_or_default()),
    )
}

fn token_matches(a: &str, b: &str) -> bool {
    if a.len() != b.len() { return false; }
    let mut diff = 0u8;
    for (x, y) in a.bytes().zip(b.bytes()) { diff |= x ^ y; }
    diff == 0
}

fn write_http(stream: &mut TcpStream, status: &str, body: &str) {
    let header = format!(
        "HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nAccess-Control-Allow-Origin: *\r\nAccess-Control-Allow-Headers: Content-Type\r\nAccess-Control-Allow-Methods: POST, OPTIONS\r\nConnection: close\r\n\r\n",
        body.len());
    let _ = stream.write_all(header.as_bytes());
    let _ = stream.write_all(body.as_bytes());
    let _ = stream.flush();
}

fn serve_client(mut stream: TcpStream, token: &str) {
    let _ = stream.set_read_timeout(Some(Duration::from_secs(10)));
    let mut buf = Vec::new();
    let mut chunk = [0u8; 4096];
    let mut header_end = None;
    let mut content_length = 0usize;
    loop {
        match stream.read(&mut chunk) {
            Ok(0) => break,
            Ok(n) => {
                buf.extend_from_slice(&chunk[..n]);
                if header_end.is_none() {
                    if let Some(pos) = buf.windows(4).position(|w| w == b"\r\n\r\n") {
                        header_end = Some(pos + 4);
                        let head = String::from_utf8_lossy(&buf[..pos]).to_lowercase();
                        for line in head.lines() {
                            if let Some(v) = line.strip_prefix("content-length:") {
                                content_length = v.trim().parse().unwrap_or(0);
                            }
                        }
                    }
                }
                if let Some(end) = header_end {
                    if buf.len() >= end + content_length { break; }
                }
                if buf.len() > 65536 { break; }
            }
            Err(_) => break,
        }
    }
    let Some(end) = header_end else { return; };
    let head = String::from_utf8_lossy(&buf[..end - 4]).to_string();
    let first = head.lines().next().unwrap_or("");
    let mut parts = first.split_whitespace();
    let method = parts.next().unwrap_or("");
    let path = parts.next().unwrap_or("");
    if method == "OPTIONS" {
        write_http(&mut stream, "204 No Content", "");
        return;
    }
    if method != "POST" || path != "/action" {
        write_http(&mut stream, "404 Not Found", "{\"ok\":false,\"message\":\"not found\"}");
        return;
    }
    let body = String::from_utf8_lossy(&buf[end..end + content_length.min(buf.len().saturating_sub(end))]).to_string();
    let got = json_field(&body, "token").unwrap_or_default();
    if !token_matches(&got, token) {
        write_http(&mut stream, "403 Forbidden", "{\"ok\":false,\"message\":\"bad token\"}");
        return;
    }
    let response = action_response(&body);
    write_http(&mut stream, "200 OK", &response);
}

fn make_token() -> String {
    let mut bytes = [0u8; 16];
    if let Ok(mut f) = fs::File::open("/dev/urandom") {
        let _ = f.read_exact(&mut bytes);
    }
    let mut out = String::new();
    for b in bytes { out.push_str(&format!("{:02x}", b)); }
    if out.chars().all(|c| c == '0') {
        let nanos = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_nanos()).unwrap_or(0);
        out = format!("{:032x}", nanos ^ (std::process::id() as u128));
    }
    out
}

fn open_window() -> i32 {
    let Some(src) = qml_path() else { eprintln!("flarium-settings: QML window file not found"); return 1; };
    let template = match fs::read_to_string(&src) {
        Ok(t) => t, Err(e) => { eprintln!("flarium-settings: cannot read {}: {e}", src.display()); return 1; }
    };
    if !template.contains("@FLARIUM_DATA@") {
        eprintln!("flarium-settings: {} has no @FLARIUM_DATA@", src.display()); return 1;
    }
    let listener = match TcpListener::bind("127.0.0.1:0") {
        Ok(l) => l,
        Err(e) => { eprintln!("flarium-settings: cannot bind local bridge: {e}"); return 1; }
    };
    let port = match listener.local_addr() {
        Ok(a) => a.port(),
        Err(e) => { eprintln!("flarium-settings: cannot read bridge address: {e}"); return 1; }
    };
    let token = make_token();
    let qml = template.replace("@FLARIUM_DATA@", &data_json(port, &token));
    let xdg = env::var("XDG_DATA_HOME").unwrap_or_else(|_| format!("{}/.local/share", env::var("HOME").unwrap_or_else(|_| "/tmp".into())));
    let pkg = PathBuf::from(xdg).join("plasma/plasmoids").join(PLUGIN);
    if let Err(e) = fs::create_dir_all(pkg.join("contents/ui")) {
        eprintln!("flarium-settings: cannot create {}: {e}", pkg.display()); return 1;
    }
    if let Err(e) = fs::write(pkg.join("contents/ui/main.qml"), qml) {
        eprintln!("flarium-settings: cannot write QML: {e}"); return 1;
    }
    let meta = format!(
        "{{\n  \"KPlugin\": {{\n    \"Id\": \"{PLUGIN}\",\n    \"Name\": \"Flair Settings\",\n    \"Description\": \"Everyday FlairiumOS settings\",\n    \"Icon\": \"flarium-settings\",\n    \"Authors\": [{{ \"Name\": \"OpenFiddles\" }}],\n    \"Category\": \"Settings\",\n    \"Version\": \"{VERSION}\",\n    \"License\": \"MIT\"\n  }},\n  \"KPackageStructure\": \"Plasma/Applet\",\n  \"X-Plasma-API-Minimum-Version\": \"6.0\"\n}}\n");
    if let Err(e) = fs::write(pkg.join("metadata.json"), meta) {
        eprintln!("flarium-settings: cannot write metadata: {e}"); return 1;
    }

    let stop = Arc::new(AtomicBool::new(false));
    let stop_thread = stop.clone();
    let token_thread = token.clone();
    let server = thread::spawn(move || {
        let _ = listener.set_nonblocking(true);
        while !stop_thread.load(Ordering::Relaxed) {
            match listener.accept() {
                Ok((stream, _)) => {
                    let _ = stream.set_nonblocking(false);
                    serve_client(stream, &token_thread);
                }
                Err(ref e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                    thread::sleep(Duration::from_millis(50));
                }
                Err(_) => thread::sleep(Duration::from_millis(50)),
            }
        }
    });

    let mut child = match Command::new("plasmawindowed").arg(PLUGIN)
        .stdout(Stdio::piped()).stderr(Stdio::piped()).spawn() {
        Ok(c) => c,
        Err(e) => {
            eprintln!("flarium-settings: cannot start plasmawindowed: {e}");
            stop.store(true, Ordering::Relaxed);
            let _ = server.join();
            return 1;
        }
    };
    let lines = Arc::new(Mutex::new(Vec::<String>::new()));
    let mut readers = Vec::new();
    if let Some(out) = child.stdout.take() {
        let sink = lines.clone();
        readers.push(thread::spawn(move || {
            for line in BufReader::new(out).lines().map_while(Result::ok) {
                println!("{line}");
                let _ = std::io::stdout().flush();
                if let Ok(mut g) = sink.lock() { g.push(line); if g.len() > 500 { let n = g.len() - 300; g.drain(0..n); } }
            }
        }));
    }
    if let Some(err) = child.stderr.take() {
        let sink = lines.clone();
        readers.push(thread::spawn(move || {
            for line in BufReader::new(err).lines().map_while(Result::ok) {
                eprintln!("{line}");
                let _ = std::io::stderr().flush();
                if let Ok(mut g) = sink.lock() { g.push(line); if g.len() > 500 { let n = g.len() - 300; g.drain(0..n); } }
            }
        }));
    }
    let status = child.wait();
    stop.store(true, Ordering::Relaxed);
    let _ = server.join();
    for r in readers { let _ = r.join(); }
    match status {
        Ok(s) => s.code().unwrap_or(1),
        Err(e) => { eprintln!("flarium-settings: plasmawindowed failed: {e}"); 1 }
    }
}

fn parse_size_args<'a>(args: &'a [String], cmd: &str) -> Result<(Option<&'a str>, bool, bool), String> {
    let mut json = false;
    let mut dry = false;
    let mut value: Option<&str> = None;
    for arg in args {
        match arg.as_str() {
            "--json" => json = true,
            "--dry-run" => dry = true,
            s if s.starts_with('-') => return Err(format!("{cmd} does not take {s}")),
            s => {
                if value.is_some() { return Err(format!("{cmd} takes one step")); }
                value = Some(s);
            }
        }
    }
    Ok((value, json, dry))
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    let code = match args.first().map(|s| s.as_str()) {
        None => open_window(),
        Some("--window") | Some("window") => open_window(),
        Some("--version") | Some("-V") => { println!("{APP} {VERSION}"); 0 }
        Some("--help") | Some("-h") | Some("help") => { usage(); 0 }
        Some("show") => match args.get(1).map(|s| s.as_str()) {
            None => { show(); 0 },
            Some("--json") if args.len() == 2 => show_json(),
            Some(other) => {
                eprintln!("flarium-settings: show does not take {other} (usage: flarium-settings show [--json])");
                2
            }
        },
        Some("appearance") => match args.get(1) {
            None => cmd_appearance(false),
            Some(v) if v == "--json" && args.len() == 2 => cmd_appearance(true),
            Some(v) if args.len() == 2 => match set_appearance(v) {
                Ok(msg) => {
                    let stored = if expected_scheme(&appearance()) == "Flarium" { "ember" } else { "breeze" };
                    println!("appearance: {stored} ({})", expected_scheme(stored));
                    println!("{msg}");
                    0
                }
                Err(e) => {
                    let stored = match v.as_str() {
                        "ember" | "Ember" => "ember",
                        "breeze" | "breeze-dark" | "Breeze" => "breeze",
                        _ => v.as_str(),
                    };
                    eprintln!("flarium-settings: appearance {stored} FAILED: {e}");
                    if !matches!(v.as_str(), "ember" | "Ember" | "breeze" | "breeze-dark" | "Breeze") { 2 } else { 1 }
                }
            },
            _ => { eprintln!("flarium-settings: appearance takes ember, breeze or --json"); 2 }
        },
        Some("night") => match args.get(1) {
            None => cmd_night(false),
            Some(v) if v == "--json" && args.len() == 2 => cmd_night(true),
            Some(v) if args.len() == 2 => match set_night(v) {
                Ok(msg) => { println!("{msg}"); 0 }
                Err(e) => {
                    eprintln!("flarium-settings: night {v} FAILED: {e}");
                    if !matches!(v.as_str(), "on" | "true" | "1" | "off" | "false" | "0") { 2 } else { 1 }
                }
            },
            _ => { eprintln!("flarium-settings: night takes on, off or --json"); 2 }
        },
        Some("battery-saver") => match args.get(1).map(|s| s.as_str()) {
            None => cmd_battery_saver(false),
            Some("--json") if args.len() == 2 => cmd_battery_saver(true),
            Some(v) if args.len() == 2 => match set_battery_saver(v) {
                Ok(msg) => { println!("{msg}"); 0 }
                Err(e) => {
                    eprintln!("flarium-settings: battery-saver {v} FAILED: {e}");
                    if !matches!(v, "on" | "true" | "1" | "off" | "false" | "0") { 2 } else { 1 }
                }
            },
            _ => { eprintln!("flarium-settings: battery-saver takes on, off or --json"); 2 }
        },
        Some("motion") => match args.get(1).map(|s| s.as_str()) {
            None => cmd_motion(false),
            Some("--json") if args.len() == 2 => cmd_motion(true),
            Some(v) if args.len() == 2 => match set_motion(v) {
                Ok(msg) => { println!("{msg}"); 0 }
                Err(e) => { eprintln!("flarium-settings: motion {v} FAILED: {e}"); 2 }
            },
            _ => { eprintln!("flarium-settings: motion takes full, reduced or --json"); 2 }
        },
        Some("nudges") | Some("update-nudges") => match args.get(1).map(|s| s.as_str()) {
            None => cmd_nudges(false),
            Some("--json") if args.len() == 2 => cmd_nudges(true),
            Some(v) if args.len() == 2 => match set_nudges(v) {
                Ok(msg) => { println!("{msg}"); 0 }
                Err(e) => { eprintln!("flarium-settings: nudges {v} FAILED: {e}"); 2 }
            },
            _ => { eprintln!("flarium-settings: nudges takes on, quiet or --json"); 2 }
        },
        Some("quiet-hours") => {
            let mut value: Option<&str> = None;
            let mut json = false;
            let mut at: Option<u16> = None;
            let mut bad = false;
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--json" if !json => json = true,
                    "--at" if at.is_none() => {
                        i += 1;
                        match args.get(i).and_then(|v| parse_hhmm(v)) {
                            Some(t) => at = Some(t),
                            None => bad = true,
                        }
                    }
                    v if value.is_none() && !v.starts_with("--") => value = Some(v),
                    _ => bad = true,
                }
                i += 1;
            }
            if bad {
                eprintln!("flarium-settings: quiet-hours takes off, HH:MM-HH:MM, --json or --at HH:MM");
                2
            } else if let Some(v) = value {
                if at.is_some() {
                    eprintln!("flarium-settings: quiet-hours --at only checks, it does not set");
                    2
                } else {
                    match set_quiet_hours(v) {
                        Ok(msg) => {
                            if json {
                                println!("{{\"quiet_hours\":{}}}", json_escape(&quiet_hours_label().unwrap_or_default()));
                            } else {
                                println!("{msg}");
                            }
                            0
                        }
                        Err(e) => { eprintln!("flarium-settings: quiet-hours {v} FAILED: {e}"); 2 }
                    }
                }
            } else {
                cmd_quiet_hours(json, at)
            }
        }
        Some("text-size") => match parse_size_args(&args[1..], "text-size") {
            Err(e) => { eprintln!("flarium-settings: {e}"); 2 }
            Ok((None, json, false)) => cmd_text_size(json),
            Ok((None, _, true)) => {
                eprintln!("flarium-settings: text-size --dry-run needs 100, 125 or 150");
                2
            }
            Ok((Some(v), json, dry)) => match set_text_size(v, dry) {
                Ok(out) => {
                    if json {
                        let num: u32 = v.trim_end_matches('%').parse().unwrap_or(0);
                        println!("{}", json_apply_result("text_size", num, &out, dry));
                    } else {
                        println!("{}", out.message);
                    }
                    0
                }
                Err(e) => {
                    eprintln!("flarium-settings: text-size {v} FAILED: {e}");
                    if matches!(v.trim_end_matches('%'), "100" | "125" | "150") { 1 } else { 2 }
                }
            },
        },
        Some("cursor-size") => match parse_size_args(&args[1..], "cursor-size") {
            Err(e) => { eprintln!("flarium-settings: {e}"); 2 }
            Ok((None, json, false)) => cmd_cursor_size(json),
            Ok((None, _, true)) => {
                eprintln!("flarium-settings: cursor-size --dry-run needs 24, 32 or 48");
                2
            }
            Ok((Some(v), json, dry)) => match set_cursor_size(v, dry) {
                Ok(out) => {
                    if json {
                        let num: u32 = v.trim_end_matches("px").parse().unwrap_or(0);
                        println!("{}", json_apply_result("cursor_size", num, &out, dry));
                    } else {
                        println!("{}", out.message);
                    }
                    0
                }
                Err(e) => {
                    eprintln!("flarium-settings: cursor-size {v} FAILED: {e}");
                    if matches!(v.trim_end_matches("px"), "24" | "32" | "48") { 1 } else { 2 }
                }
            },
        },
        Some("clock") => match parse_size_args(&args[1..], "clock") {
            Err(e) => { eprintln!("flarium-settings: {e}"); 2 }
            Ok((None, json, false)) => cmd_clock(json),
            Ok((None, _, true)) => {
                eprintln!("flarium-settings: clock --dry-run needs 12 or 24");
                2
            }
            Ok((Some(v), json, dry)) => match set_clock(v, dry) {
                Ok(out) => {
                    if json {
                        let num: u32 = v.parse().unwrap_or(0);
                        println!("{}", json_apply_result("clock", num, &out, dry));
                    } else {
                        println!("{}", out.message);
                    }
                    0
                }
                Err(e) => {
                    eprintln!("flarium-settings: clock {v} FAILED: {e}");
                    if matches!(v, "12" | "24") { 1 } else { 2 }
                }
            },
        },
        Some("charge-limit") => match parse_size_args(&args[1..], "charge-limit") {
            Err(e) => { eprintln!("flarium-settings: {e}"); 2 }
            Ok((None, json, false)) => cmd_charge_limit(json),
            Ok((None, _, true)) => {
                eprintln!("flarium-settings: charge-limit --dry-run needs 80 or 100");
                2
            }
            Ok((Some(v), json, dry)) => match set_charge_limit(v, dry) {
                Ok(out) => {
                    if json {
                        let num: u32 = v.strip_suffix('%').unwrap_or(v).parse().unwrap_or(0);
                        println!("{}", json_apply_result("charge_limit", num, &out, dry));
                    } else {
                        println!("{}", out.message);
                    }
                    0
                }
                Err(e) => {
                    eprintln!("flarium-settings: charge-limit {v} FAILED: {e}");
                    if matches!(v.strip_suffix('%').unwrap_or(v), "80" | "100") { 1 } else { 2 }
                }
            },
        },
        Some("usb-power") => match args.get(1).map(|s| s.as_str()) {
            None => cmd_usb_power(false),
            Some("--json") if args.len() == 2 => cmd_usb_power(true),
            _ => { eprintln!("flarium-settings: usb-power takes only --json (it is read-only)"); 2 }
        },
        Some("ports") => match args.get(1).map(|s| s.as_str()) {
            None => cmd_ports(false),
            Some("--json") if args.len() == 2 => cmd_ports(true),
            _ => { eprintln!("flarium-settings: ports takes only --json (it is read-only)"); 2 }
        },
        Some("watchdog") => match args.get(1).map(|s| s.as_str()) {
            None => cmd_watchdog(false),
            Some("--json") if args.len() == 2 => cmd_watchdog(true),
            _ => { eprintln!("flarium-settings: watchdog takes only --json (it is read-only and never opens the device)"); 2 }
        },
        Some("tpm") => match args.get(1).map(|s| s.as_str()) {
            None => cmd_tpm(false),
            Some("--json") if args.len() == 2 => cmd_tpm(true),
            _ => { eprintln!("flarium-settings: tpm takes only --json (it is read-only and never opens the device)"); 2 }
        },
        Some("support-card") => match args.get(1).map(|s| s.as_str()) {
            None => cmd_support_card(false),
            Some("--json") if args.len() == 2 => cmd_support_card(true),
            _ => { eprintln!("flarium-settings: support-card takes only --json"); 2 }
        },
        Some("update") => run_cmd("flarium-update", &["check"]),
        Some(other) => { eprintln!("flarium-settings: unknown command: {other}"); usage(); 2 }
    };
    if code != 0 { std::process::exit(code); }
}
