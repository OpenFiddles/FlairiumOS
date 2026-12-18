//! flarium-power -- power off, reboot or halt in Rust.
//!
//! Installed as poweroff, reboot and halt; the action follows argv[0].

fn main() {
    let argv0 = std::env::args().next().unwrap_or_default();
    let name = std::path::Path::new(&argv0)
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("poweroff");
    let cmd: libc::c_int = match name {
        "reboot" => 0x01234567u32 as libc::c_int, // RB_AUTOBOOT
        "halt" => 0xcdef0123u32 as libc::c_int,   // RB_HALT_SYSTEM
        _ => 0x4321fedcu32 as libc::c_int,        // RB_POWER_OFF
    };
    unsafe {
        libc::sync();
        let rc = libc::reboot(cmd);
        if rc != 0 {
            eprintln!("{}: reboot syscall failed: {}", name, std::io::Error::last_os_error());
            std::process::exit(1);
        }
    }
}
