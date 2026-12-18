//! flarium-ntpd -- one-shot NTP (SNTP) client in Rust.
//!
//!   flarium-ntpd -q -n -p SERVER[:PORT]
//!
//! Sends one NTP v3 request to SERVER, validates the reply, sets the system
//! clock from the four timestamps, and prints the offset in the form
//! flarium-clock reads:
//!   ntpd: reply from 1.2.3.4: offset:+0.001234 delay:0.010000 status:0x0
//!   ntpd: setting time to 2026-12-17 21:00:00 (offset +0.001234s)

use std::io::Write;
use std::net::{ToSocketAddrs, UdpSocket};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

const NTP_EPOCH: f64 = 2_208_988_800.0;

fn write_timestamp(buf: &mut [u8], unix: f64) {
    let ntp = unix + NTP_EPOCH;
    let secs = ntp.floor();
    let frac = ntp - secs;
    buf[0..4].copy_from_slice(&(secs as u32).to_be_bytes());
    buf[4..8].copy_from_slice(&((frac * 4294967296.0) as u32).to_be_bytes());
}

fn read_timestamp(buf: &[u8]) -> f64 {
    let secs = u32::from_be_bytes([buf[0], buf[1], buf[2], buf[3]]) as f64;
    let frac = u32::from_be_bytes([buf[4], buf[5], buf[6], buf[7]]) as f64 / 4294967296.0;
    secs - NTP_EPOCH + frac
}

fn utc_string(unix: f64) -> String {
    let secs = unix.floor() as i64;
    let days = secs.div_euclid(86400);
    let rem = secs.rem_euclid(86400);
    let (h, m, s) = (rem / 3600, (rem % 3600) / 60, rem % 60);
    // Civil date from days since 1970-01-01 (Howard Hinnant's algorithm).
    let z = days + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let mo = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if mo <= 2 { y + 1 } else { y };
    format!("{:04}-{:02}-{:02} {:02}:{:02}:{:02}", y, mo, d, h, m, s)
}

fn now_unix() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0)
}

fn set_clock(unix: f64) -> bool {
    let secs = unix.floor() as i64;
    let nsec = ((unix - unix.floor()) * 1e9) as i64;
    let ts = libc::timespec {
        tv_sec: secs as _,
        tv_nsec: nsec as libc::c_long,
    };
    unsafe { libc::clock_settime(libc::CLOCK_REALTIME, &ts) == 0 }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.iter().any(|a| a == "--version" || a == "-v") {
        println!("{}", flarium_userland::version_line("flarium-ntpd"));
        return;
    }
    let mut server: Option<String> = None;
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "-q" | "--quit" | "-n" | "--foreground" => {}
            "-p" | "--peer" | "--server" => {
                i += 1;
                if i < args.len() {
                    server = Some(args[i].clone());
                }
            }
            a if !a.starts_with('-') => server = Some(a.to_string()),
            _ => {}
        }
        i += 1;
    }
    let Some(server) = server else {
        eprintln!("usage: flarium-ntpd -q -n -p SERVER[:PORT]");
        std::process::exit(2);
    };
    let (host, port) = match server.rsplit_once(':') {
        Some((h, p)) if p.chars().all(|c| c.is_ascii_digit()) && !h.contains(':') => {
            (h.to_string(), p.parse::<u16>().unwrap_or(123))
        }
        _ => (server.clone(), 123u16),
    };
    let addr = match (host.as_str(), port).to_socket_addrs() {
        Ok(mut it) => it.next(),
        Err(_) => None,
    };
    let Some(addr) = addr else {
        eprintln!("ntpd: cannot resolve {}", server);
        std::process::exit(1);
    };
    let bind = if addr.is_ipv6() { "[::]:0" } else { "0.0.0.0:0" };
    let socket = match UdpSocket::bind(bind) {
        Ok(s) => s,
        Err(e) => {
            eprintln!("ntpd: socket: {}", e);
            std::process::exit(1);
        }
    };
    let _ = socket.set_read_timeout(Some(Duration::from_secs(5)));
    let t1 = now_unix();
    let mut packet = [0u8; 48];
    packet[0] = 0x1b; // LI = 0, VN = 3, Mode = 3 (client)
    write_timestamp(&mut packet[40..48], t1);
    if let Err(e) = socket.send_to(&packet, addr) {
        eprintln!("ntpd: send: {}", e);
        std::process::exit(1);
    }
    let mut buf = [0u8; 128];
    let (n, from) = match socket.recv_from(&mut buf) {
        Ok(v) => v,
        Err(e) => {
            eprintln!("ntpd: no reply from {}: {}", server, e);
            std::process::exit(1);
        }
    };
    let t4 = now_unix();
    if n < 48 {
        eprintln!("ntpd: short reply from {}", from);
        std::process::exit(1);
    }
    let mode = buf[0] & 0x07;
    if mode != 4 && mode != 5 {
        eprintln!("ntpd: bad reply mode {} from {}", mode, from);
        std::process::exit(1);
    }
    let t2 = read_timestamp(&buf[32..40]);
    let t3 = read_timestamp(&buf[40..48]);
    if t2 <= 0.0 || t3 <= 0.0 {
        eprintln!("ntpd: reply has no valid transmit timestamp");
        std::process::exit(1);
    }
    let offset = ((t2 - t1) + (t3 - t4)) / 2.0;
    let delay = (t4 - t1) - (t3 - t2);
    println!(
        "ntpd: reply from {}: offset:{:+.6} delay:{:.6} status:0x0",
        from.ip(),
        offset,
        delay
    );
    let new_time = t4 + offset;
    let _ = std::io::stdout().flush();
    if !set_clock(new_time) {
        eprintln!("ntpd: clock_settime failed: {}", std::io::Error::last_os_error());
        std::process::exit(1);
    }
    println!(
        "ntpd: setting time to {} (offset {:+.6}s)",
        utc_string(new_time),
        offset
    );
}
