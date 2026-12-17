//! airsh: FlairiumOS Rust `no_std` shell and builtin applets for AirBase.
//!
//! Runs on the serial console without libc, BusyBox or any Alpine file.
//! Builtins: help, version, echo, cat, ls, uname, hostname, mounts, airhello,
//! poweroff, reboot, exit.
#![no_std]
#![no_main]

use airbase::*;
const PROMPT: &[u8] = b"flairium:~# ";
const BANNER: &[u8] = b"AirShell (Rust no_std, AirBase) - type 'help' for builtins\n";

fn is_space(b: u8) -> bool {
    b == b' ' || b == b'\t' || b == b'\r' || b == b'\n'
}

struct Args<'a> {
    line: &'a [u8],
    pos: usize,
}

impl<'a> Args<'a> {
    fn next(&mut self) -> Option<&'a [u8]> {
        while self.pos < self.line.len() && is_space(self.line[self.pos]) {
            self.pos += 1;
        }
        if self.pos >= self.line.len() {
            return None;
        }
        let start = self.pos;
        while self.pos < self.line.len() && !is_space(self.line[self.pos]) {
            self.pos += 1;
        }
        Some(&self.line[start..self.pos])
    }
}

fn do_uname() {
    let u = uname();
    write_str(1, field_str(&u.sysname));
    write_str(1, b" ");
    write_str(1, field_str(&u.nodename));
    write_str(1, b" ");
    write_str(1, field_str(&u.release));
    write_str(1, b" ");
    write_str(1, field_str(&u.version));
    write_str(1, b" ");
    write_str(1, field_str(&u.machine));
    write_str(1, b"\n");
}

fn do_cat(path: &[u8]) {
    let mut c = [0u8; 256];
    let p = cbuf(&mut c, path);
    let fd = unsafe { syscall3(SYS_OPEN, p.as_ptr() as usize, 0, 0) };
    if fd < 0 {
        write_str(1, b"cat: cannot open ");
        write_str(1, path);
        write_str(1, b"\n");
        return;
    }
    let mut buf = [0u8; 1024];
    loop {
        let n = unsafe { syscall3(SYS_READ, fd as usize, buf.as_mut_ptr() as usize, buf.len()) };
        if n <= 0 {
            break;
        }
        write_str(1, &buf[..n as usize]);
    }
    unsafe {
        syscall1(SYS_CLOSE, fd as usize);
    }
}

fn type_char(d_type: u8) -> u8 {
    match d_type {
        4 => b'/',
        10 => b'@',
        _ => b' ',
    }
}

fn do_ls(path: &[u8]) {
    let mut failed = false;
    let r = list_dir(path, |name, d_type| {
        write_str(1, name);
        let t = type_char(d_type);
        if t != b' ' {
            write_str(1, &[t]);
        }
        write_str(1, b"\n");
    });
    if r < 0 {
        failed = true;
    }
    if failed {
        write_str(1, b"ls: cannot open ");
        write_str(1, path);
        write_str(1, b"\n");
    }
}

fn run_program(path: &[u8], args: &[&[u8]]) {
    let mut cpath = [0u8; 128];
    let p = cbuf(&mut cpath, path);
    let mut ptrs: [*const u8; 16] = [core::ptr::null(); 16];
    let mut n = 0;
    if args.len() + 1 < ptrs.len() {
        ptrs[n] = p.as_ptr();
        n += 1;
        for a in args {
            ptrs[n] = a.as_ptr();
            n += 1;
        }
    }
    let env: [*const u8; 3] = [
        b"PATH=/bin:/usr/bin:/sbin:/usr/sbin\0".as_ptr(),
        b"HOME=/root\0".as_ptr(),
        core::ptr::null(),
    ];
    let pid = fork();
    if pid == 0 {
        unsafe {
            execve(p.as_ptr(), ptrs.as_ptr(), env.as_ptr());
        }
        write_str(1, b"airsh: cannot exec ");
        write_str(1, path);
        write_str(1, b"\n");
        exit(127);
    } else if pid > 0 {
        let mut st = 0i32;
        wait_pid(pid as i32, &mut st);
    } else {
        write_str(1, b"airsh: fork failed\n");
    }
}

fn power(cmd: usize, name: &[u8]) {
    write_str(1, b"AirBase: ");
    write_str(1, name);
    write_str(1, b" requested\n");
    unsafe {
        syscall4(SYS_REBOOT, 0xfee1dead, 672274793, cmd, 0);
    }
    // Fallback: sleep so the caller sees the message if reboot was refused.
    sleep_ms(1000);
}

/// Returns true if the shell should exit.
fn execute(line: &[u8]) -> bool {
    let mut args = Args { line, pos: 0 };
    let cmd = match args.next() {
        Some(c) => c,
        None => return false,
    };
    match cmd {
        b"help" => {
            write_str(1, b"builtins: help version echo cat ls uname hostname mounts airhello poweroff reboot exit\n");
            write_str(1, b"paths:    /usr/bin/airhello (C program compiled against AirLibc)\n");
        }
        b"version" => {
            write_str(1, b"FlairiumOS AirBase 0.1 - Rust no_std init/shell, AirLibc runtime, EmberKen kernel\n");
        }
        b"echo" => {
            let mut first = true;
            while let Some(a) = args.next() {
                if !first {
                    write_str(1, b" ");
                }
                first = false;
                write_str(1, a);
            }
            write_str(1, b"\n");
        }
        b"cat" => match args.next() {
            Some(p) => do_cat(p),
            None => write_str(1, b"cat: missing file\n"),
        },
        b"ls" => {
            let p = args.next().unwrap_or(b"/");
            do_ls(p);
        }
        b"uname" => do_uname(),
        b"hostname" => {
            let u = uname();
            write_str(1, field_str(&u.nodename));
            write_str(1, b"\n");
        }
        b"mounts" => do_cat(b"/proc/mounts"),
        b"airhello" => run_program(b"/usr/bin/airhello", &[]),
        b"/usr/bin/airhello" => run_program(b"/usr/bin/airhello", &[]),
        b"poweroff" => power(0x4321fedc, b"poweroff"),
        b"reboot" => power(0x1234567, b"reboot"),
        b"exit" => return true,
        _ => {
            write_str(1, b"airsh: unknown command '");
            write_str(1, cmd);
            write_str(1, b"' (try help)\n");
        }
    }
    false
}

#[no_mangle]
pub extern "C" fn rust_main(_sp: *const usize) -> ! {
    write_str(1, BANNER);
    let mut line = [0u8; 512];
    loop {
        write_str(1, PROMPT);
        let mut len = 0usize;
        // Read one line.
        loop {
            let mut ch = [0u8; 1];
            let n = read_stdin(&mut ch);
            if n <= 0 {
                if len == 0 {
                    // EOF/console lost: exit so PID 1 can respawn us.
                    exit(0);
                }
                break;
            }
            let b = ch[0];
            if b == b'\r' || b == b'\n' {
                write_str(1, b"\n");
                break;
            }
            if b == 0x7f || b == 0x08 {
                if len > 0 {
                    len -= 1;
                    write_str(1, b"\x08 \x08");
                }
                continue;
            }
            if len < line.len() {
                line[len] = b;
                len += 1;
                write_str(1, &[b]);
            }
        }
        if execute(&line[..len]) {
            return_end();
        }
    }
}

fn return_end() -> ! {
    exit(0);
}
