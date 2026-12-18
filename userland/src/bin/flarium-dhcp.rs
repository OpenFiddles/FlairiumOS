//! flarium-dhcp -- DHCPv4 client in Rust.
//!
//!   flarium-dhcp -i IFACE [-q] [-n] [-f] [-t TRIES] [-T SECONDS] [-s SCRIPT]
//! Runs a real DORA exchange on IFACE, applies the lease with `ip`, writes
//! /etc/resolv.conf from option 6.

use std::fs;
use std::io::Write;
use std::net::{Ipv4Addr, SocketAddrV4, UdpSocket};
use std::time::{Duration, Instant};

const DHCP_MAGIC: [u8; 4] = [99, 130, 83, 99];

fn cstr(s: &str) -> std::ffi::CString {
    std::ffi::CString::new(s).unwrap_or_else(|_| std::ffi::CString::new("").unwrap())
}

fn random_xid() -> u32 {
    let mut b = [0u8; 4];
    if let Ok(mut f) = fs::File::open("/dev/urandom") {
        use std::io::Read;
        let _ = f.read_exact(&mut b);
    }
    u32::from_be_bytes(b) | 1
}

#[repr(C)]
struct IfReq {
    name: [libc::c_char; 16],
    data: [u8; 24],
}

fn mac_of(iface: &str) -> Option<[u8; 6]> {
    if iface.len() >= 16 {
        return None;
    }
    let fd = unsafe { libc::socket(libc::AF_INET, libc::SOCK_DGRAM, 0) };
    if fd < 0 {
        return None;
    }
    let mut req: IfReq = unsafe { std::mem::zeroed() };
    for (i, b) in iface.as_bytes().iter().enumerate() {
        req.name[i] = *b as libc::c_char;
    }
    let rc = unsafe { libc::ioctl(fd, libc::SIOCGIFHWADDR as _, &mut req) };
    unsafe { libc::close(fd) };
    if rc != 0 {
        return None;
    }
    let mut mac = [0u8; 6];
    mac.copy_from_slice(&req.data[2..8]);
    Some(mac)
}

struct Lease {
    yiaddr: Ipv4Addr,
    subnet: Option<Ipv4Addr>,
    routers: Vec<Ipv4Addr>,
    dns: Vec<Ipv4Addr>,
    server_id: Option<Ipv4Addr>,
    msg_type: u8,
}

fn parse_reply(buf: &[u8], xid: u32, mac: &[u8; 6]) -> Option<Lease> {
    if buf.len() < 240 || buf[0] != 2 || buf[4..8] != xid.to_be_bytes() {
        return None;
    }
    if buf[28..34] != mac[..] && !mac.iter().all(|&b| b == 0) {
    }
    if buf[236..240] != DHCP_MAGIC {
        return None;
    }
    let yiaddr = Ipv4Addr::new(buf[16], buf[17], buf[18], buf[19]);
    let mut msg_type = 0u8;
    let mut subnet = None;
    let mut routers = Vec::new();
    let mut dns = Vec::new();
    let mut server_id = None;
    let mut i = 240;
    while i < buf.len() {
        let code = buf[i];
        i += 1;
        match code {
            0 => continue,
            255 => break,
            _ => {
                if i >= buf.len() {
                    break;
                }
                let len = buf[i] as usize;
                i += 1;
                if i + len > buf.len() {
                    break;
                }
                let opt = &buf[i..i + len];
                i += len;
                match code {
                    1 if len >= 4 => subnet = Some(Ipv4Addr::new(opt[0], opt[1], opt[2], opt[3])),
                    3 => {
                        for c in opt.chunks_exact(4) {
                            routers.push(Ipv4Addr::new(c[0], c[1], c[2], c[3]));
                        }
                    }
                    6 => {
                        for c in opt.chunks_exact(4) {
                            dns.push(Ipv4Addr::new(c[0], c[1], c[2], c[3]));
                        }
                    }
                    53 if !opt.is_empty() => msg_type = opt[0],
                    54 if len >= 4 => server_id = Some(Ipv4Addr::new(opt[0], opt[1], opt[2], opt[3])),
                    _ => {}
                }
            }
        }
    }
    Some(Lease { yiaddr, subnet, routers, dns, server_id, msg_type })
}

fn build_packet(msg_type: u8, xid: u32, mac: &[u8; 6], requested: Option<Ipv4Addr>, server_id: Option<Ipv4Addr>) -> Vec<u8> {
    let mut p = vec![0u8; 240];
    p[0] = 1;
    p[1] = 1;
    p[2] = 6;
    p[4..8].copy_from_slice(&xid.to_be_bytes());
    p[10..12].copy_from_slice(&0x8000u16.to_be_bytes());
    p[28..34].copy_from_slice(mac);
    p[236..240].copy_from_slice(&DHCP_MAGIC);
    let mut opt = Vec::new();
    opt.extend_from_slice(&[53, 1, msg_type]);
    opt.extend_from_slice(&[61, 7, 1]);
    opt.extend_from_slice(mac);
    if let Some(ip) = requested {
        opt.extend_from_slice(&[50, 4]);
        opt.extend_from_slice(&ip.octets());
    }
    if let Some(ip) = server_id {
        opt.extend_from_slice(&[54, 4]);
        opt.extend_from_slice(&ip.octets());
    }
    opt.extend_from_slice(&[55, 7, 1, 3, 6, 12, 15, 28, 51]);
    opt.push(255);
    p.extend_from_slice(&opt);
    p
}

fn netmask_prefix(mask: Ipv4Addr) -> u8 {
    let ones = u32::from(mask).leading_ones() as u8;
    if ones == 0 { 24 } else { ones }
}

fn run_ip(args: &[&str]) -> bool {
    std::process::Command::new("ip")
        .args(args)
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

fn apply_lease(iface: &str, lease: &Lease) -> bool {
    let prefix = lease.subnet.map(netmask_prefix).unwrap_or(24);
    let addr = format!("{}/{}", lease.yiaddr, prefix);
    let _ = run_ip(&["link", "set", "dev", iface, "up"]);
    let ok_addr = run_ip(&["addr", "replace", &addr, "dev", iface]);
    let mut ok_route = true;
    if let Some(gw) = lease.routers.first() {
        ok_route = run_ip(&["route", "replace", "default", "via", &gw.to_string(), "dev", iface]);
    }
    let mut resolv = String::new();
    for d in &lease.dns {
        resolv.push_str(&format!("nameserver {}\n", d));
    }
    if !resolv.is_empty() {
        let _ = fs::write("/etc/resolv.conf", resolv);
    }
    ok_addr && ok_route
}

fn recv_type(sock: &UdpSocket, xid: u32, mac: &[u8; 6], want: u8, deadline: Instant) -> Option<Lease> {
    loop {
        let now = Instant::now();
        if now >= deadline {
            return None;
        }
        let left = deadline.duration_since(now);
        let _ = sock.set_read_timeout(Some(left.max(Duration::from_millis(10))));
        let mut buf = [0u8; 1500];
        match sock.recv_from(&mut buf) {
            Ok((n, _)) => {
                if let Some(l) = parse_reply(&buf[..n], xid, mac) {
                    if l.msg_type == want {
                        return Some(l);
                    }
                    if l.msg_type == 6 {
                        return None;
                    }
                }
            }
            Err(_) => return None,
        }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.iter().any(|a| a == "--version" || a == "-v") {
        println!("{}", flarium_userland::version_line("flarium-dhcp"));
        return;
    }
    let mut iface: Option<String> = None;
    let mut tries = 3u32;
    let mut timeout = 1.0f64;
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "-i" | "--interface" => {
                i += 1;
                if i < args.len() { iface = Some(args[i].clone()); }
            }
            "-t" | "--tries" => {
                i += 1;
                if i < args.len() { tries = args[i].parse().unwrap_or(3); }
            }
            "-T" | "--timeout" => {
                i += 1;
                if i < args.len() { timeout = args[i].parse().unwrap_or(1.0); }
            }
            "-s" | "--script" => { i += 1; }
            "-f" | "--foreground" | "-q" | "--quit" | "-n" | "--now" => {}
            _ => {}
        }
        i += 1;
    }
    let Some(iface) = iface else {
        eprintln!("usage: flarium-dhcp -i IFACE [-t TRIES] [-T SECONDS]");
        std::process::exit(2);
    };
    let Some(mac) = mac_of(&iface) else {
        eprintln!("flarium-dhcp: {} has no MAC address", iface);
        std::process::exit(1);
    };
    let sock = match UdpSocket::bind("0.0.0.0:68") {
        Ok(s) => s,
        Err(e) => {
            eprintln!("flarium-dhcp: cannot bind port 68: {}", e);
            std::process::exit(1);
        }
    };
    let _ = sock.set_broadcast(true);
    let iface_c = cstr(&iface);
    let rc = unsafe {
        libc::setsockopt(
            std::os::unix::io::AsRawFd::as_raw_fd(&sock),
            libc::SOL_SOCKET,
            libc::SO_BINDTODEVICE,
            iface_c.as_ptr() as *const libc::c_void,
            iface_c.as_bytes().len() as libc::socklen_t,
        )
    };
    if rc != 0 {
        eprintln!("flarium-dhcp: cannot bind to {}: {}", iface, std::io::Error::last_os_error());
        std::process::exit(1);
    }
    let xid = random_xid();
    let broadcast = SocketAddrV4::new(Ipv4Addr::new(255, 255, 255, 255), 67);
    let mut offer: Option<Lease> = None;
    for _ in 0..tries.max(1) {
        let pkt = build_packet(1, xid, &mac, None, None);
        if sock.send_to(&pkt, broadcast).is_err() {
            continue;
        }
        let deadline = Instant::now() + Duration::from_secs_f64(timeout.max(0.1));
        if let Some(l) = recv_type(&sock, xid, &mac, 2, deadline) {
            offer = Some(l);
            break;
        }
    }
    let Some(offer) = offer else {
        eprintln!("flarium-dhcp: no DHCP offer on {}", iface);
        std::process::exit(1);
    };
    if offer.yiaddr.is_unspecified() {
        eprintln!("flarium-dhcp: server offered 0.0.0.0");
        std::process::exit(1);
    }
    let mut lease: Option<Lease> = None;
    for _ in 0..tries.max(1) {
        let pkt = build_packet(3, xid, &mac, Some(offer.yiaddr), offer.server_id);
        if sock.send_to(&pkt, broadcast).is_err() {
            continue;
        }
        let deadline = Instant::now() + Duration::from_secs_f64(timeout.max(0.1));
        if let Some(l) = recv_type(&sock, xid, &mac, 5, deadline) {
            lease = Some(l);
            break;
        }
    }
    let Some(lease) = lease else {
        eprintln!("flarium-dhcp: no DHCP ack on {}", iface);
        std::process::exit(1);
    };
    let lease = Lease {
        yiaddr: lease.yiaddr,
        subnet: lease.subnet.or(offer.subnet),
        routers: if lease.routers.is_empty() { offer.routers.clone() } else { lease.routers.clone() },
        dns: if lease.dns.is_empty() { offer.dns.clone() } else { lease.dns.clone() },
        server_id: lease.server_id.or(offer.server_id),
        msg_type: lease.msg_type,
    };
    if !apply_lease(&iface, &lease) {
        eprintln!("flarium-dhcp: lease {} received but applying it failed", lease.yiaddr);
        std::process::exit(1);
    }
    let _ = std::io::stdout().flush();
    if !args.iter().any(|a| a == "-q") {
        println!(
            "udhcpc: lease of {} obtained from {}, lease time ignored",
            lease.yiaddr,
            lease.server_id.map(|s| s.to_string()).unwrap_or_default()
        );
    }
}
