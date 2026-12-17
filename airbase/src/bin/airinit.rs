//! airinit: FlairiumOS PID 1 for the Alpine-free AirBase rootfs.
//!
//! Mounts /proc, /sys and /dev, prints the EmberKen kernel identity, then runs
//! /bin/airsh forever (respawning it if it exits). No BusyBox, no OpenRC, no
//! musl, no Alpine files.
#![no_std]
#![no_main]

use airbase::*;
#[no_mangle]
pub extern "C" fn rust_main(_sp: *const usize) -> ! {
    write_str(1, b"\nAirBase init: FlairiumOS Rust PID 1 starting\n");

    // Core pseudo filesystems.
    let null = 0usize;
    for (src, tgt, fstype) in [
        (b"/proc\0".as_ptr(), b"/proc\0".as_ptr(), b"proc\0".as_ptr()),
        (b"/sys\0".as_ptr(), b"/sys\0".as_ptr(), b"sysfs\0".as_ptr()),
        (b"/dev\0".as_ptr(), b"/dev\0".as_ptr(), b"devtmpfs\0".as_ptr()),
        (b"tmpfs\0".as_ptr(), b"/tmp\0".as_ptr(), b"tmpfs\0".as_ptr()),
        (b"tmpfs\0".as_ptr(), b"/run\0".as_ptr(), b"tmpfs\0".as_ptr()),
    ] {
        unsafe { syscall6(SYS_MOUNT, src as usize, tgt as usize, fstype as usize, 0, null, null) };
    }

    let h = b"flairium\0";
    unsafe {
        syscall2(SYS_SETHOSTNAME, h.as_ptr() as usize, 8);
    }

    let u = uname();
    write_str(1, b"AirBase: kernel ");
    write_str(1, field_str(&u.sysname));
    write_str(1, b" ");
    write_str(1, field_str(&u.release));
    write_str(1, b" ");
    write_str(1, field_str(&u.machine));
    write_str(1, b"\n");

    let mut buf = [0u8; 512];
    let n = read_file(b"/proc/version", &mut buf);
    if n > 0 {
        write_str(1, b"AirBase: /proc/version: ");
        write_str(1, &buf[..n as usize]);
        if buf[(n as usize) - 1] != b'\n' {
            write_str(1, b"\n");
        }
    }
    write_str(1, b"AirBase: rootfs is an initramfs built from scratch (EmberKen + AirLibc + Rust)\n");
    write_str(1, b"AirBase: launching /bin/airsh on the serial console\n\n");

    let env: [*const u8; 4] = [
        b"PATH=/bin:/usr/bin:/sbin:/usr/sbin\0".as_ptr(),
        b"HOME=/root\0".as_ptr(),
        b"TERM=linux\0".as_ptr(),
        core::ptr::null(),
    ];
    let shell = b"/bin/airsh\0";
    let argv: [*const u8; 2] = [shell.as_ptr(), core::ptr::null()];

    loop {
        let pid = fork();
        if pid == 0 {
            unsafe {
                execve(shell.as_ptr(), argv.as_ptr(), env.as_ptr());
            }
            write_str(1, b"AirBase: exec /bin/airsh failed\n");
            exit(127);
        } else if pid > 0 {
            let mut status = 0i32;
            wait_pid(pid as i32, &mut status);
            write_str(1, b"\nAirBase: airsh exited, status=");
            print_dec(1, status);
            write_str(1, b"; respawning\n");
            sleep_ms(200);
        } else {
            write_str(1, b"AirBase: fork failed, retrying\n");
            sleep_ms(500);
        }
    }
}
