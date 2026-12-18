//! airsh: FlairiumOS Rust `no_std` shell and builtin applets for AirBase.
#![no_std]
#![no_main]

use airbase::*;
const PROMPT: &[u8] = b"flairium:~# ";
const BANNER: &[u8] = b"AirShell (Rust no_std, AirBase) - type 'help' for builtins\n";

fn is_space(b: u8) -> bool { b == b' ' || b == b'\t' || b == b'\r' || b == b'\n' }

struct Args<'a> { line: &'a [u8], pos: usize }

impl<'a> Args<'a> {
    fn next(&mut self) -> Option<&'a [u8]> {
        while self.pos < self.line.len() && is_space(self.line[self.pos]) { self.pos += 1; }
        if self.pos >= self.line.len() { return None; }
        let start = self.pos;
        while self.pos < self.line.len() && !is_space(self.line[self.pos]) { self.pos += 1; }
        Some(&self.line[start..self.pos])
    }
}

fn do_uname() {
    let u = uname();
    // Build the whole line, then write it with one syscall so console output
    // from the kernel cannot split it.
    let mut line = [0u8; 512];
    let mut n = 0usize;
    for (i, part) in [
        field_str(&u.sysname),
        field_str(&u.nodename),
        field_str(&u.release),
        field_str(&u.version),
        field_str(&u.machine),
    ]
    .iter()
    .enumerate()
    {
        if i > 0 {
            line[n] = b' ';
            n += 1;
        }
        let mut j = 0usize;
        while j < part.len() && n < line.len() - 1 {
            line[n] = part[j];
            n += 1;
            j += 1;
        }
    }
    line[n] = b'\n';
    n += 1;
    write_str(1, &line[..n]);
}

fn do_cat(path: &[u8]) {
    let mut c = [0u8; 256];
    let p = cbuf(&mut c, path);
    let fd = unsafe { syscall3(SYS_OPEN, p.as_ptr() as usize, 0, 0) };
    if fd < 0 { write_str(1, b"cat: cannot open "); write_str(1, path); write_str(1, b"\n"); return; }
    let mut buf = [0u8; 1024];
    loop {
        let n = unsafe { syscall3(SYS_READ, fd as usize, buf.as_mut_ptr() as usize, buf.len()) };
        if n <= 0 { break; }
        write_str(1, &buf[..n as usize]);
    }
    unsafe { syscall1(SYS_CLOSE, fd as usize); }
}

fn type_char(d_type: u8) -> u8 { match d_type { 4 => b'/', 10 => b'@', _ => b' ' } }

fn do_ls(path: &[u8]) {
    let mut failed = false;
    let r = list_dir(path, |name, d_type| {
        write_str(1, name);
        let t = type_char(d_type);
        if t != b' ' { write_str(1, &[t]); }
        write_str(1, b"\n");
    });
    if r < 0 { failed = true; }
    if failed { write_str(1, b"ls: cannot open "); write_str(1, path); write_str(1, b"\n"); }
}

fn copy_cstr<'a>(buf: &'a mut [u8], src: &[u8]) -> Option<&'a [u8]> {
    if src.len() + 1 > buf.len() { return None; }
    buf[..src.len()].copy_from_slice(src);
    buf[src.len()] = 0;
    Some(&buf[..=src.len()])
}

fn run_program(path: &[u8], args: &[&[u8]]) {
    let mut cpath = [0u8; 128];
    let p = cbuf(&mut cpath, path);
    let mut argbuf = [[0u8; 128]; 8];
    let mut ptrs: [*const u8; 16] = [core::ptr::null(); 16];
    let mut n = 0;
    if args.len() + 1 < ptrs.len() && args.len() <= argbuf.len() {
        ptrs[n] = p.as_ptr(); n += 1;
        for (i, a) in args.iter().enumerate() {
            let len = core::cmp::min(a.len(), 127);
            argbuf[i][..len].copy_from_slice(&a[..len]);
            argbuf[i][len] = 0;
            ptrs[n] = argbuf[i].as_ptr(); n += 1;
        }
    }
    let env: [*const u8; 3] = [
        b"PATH=/bin:/usr/bin:/sbin:/usr/sbin\0".as_ptr(),
        b"HOME=/root\0".as_ptr(),
        core::ptr::null(),
    ];
    let pid = fork();
    if pid == 0 {
        unsafe { execve(p.as_ptr(), ptrs.as_ptr(), env.as_ptr()); }
        write_str(1, b"airsh: cannot exec "); write_str(1, path); write_str(1, b"\n");
        exit(127);
    } else if pid > 0 {
        let mut st = 0i32;
        wait_pid(pid as i32, &mut st);
    } else {
        write_str(1, b"airsh: fork failed\n");
    }
}

fn power(cmd: usize, name: &[u8]) {
    write_str(1, b"AirBase: "); write_str(1, name); write_str(1, b" requested\n");
    unsafe { syscall4(SYS_REBOOT, 0xfee1dead, 672274793, cmd, 0); }
    sleep_ms(1000);
}

fn execute(line: &[u8]) -> bool {
    let mut args = Args { line, pos: 0 };
    let cmd = match args.next() { Some(c) => c, None => return false };
    match cmd {
        b"help" => {
            write_str(1, b"builtins: help version echo cat ls uname hostname mounts airhello airhello_dyn airrust_dyn airjson_dyn poweroff reboot exit\n");
            write_str(1, b"paths:    /usr/bin/airhello (static C on AirLibc)\n");
            write_str(1, b"          /usr/bin/airhello_dyn (dynamic C on libairlibc.so + ld-airlibc.so)\n");
            write_str(1, b"          /usr/bin/airrust_dyn (dynamic Rust std on libairlibc.so)\n");
            write_str(1, b"          /usr/bin/airjson_dyn (upstream cJSON shared lib on libairlibc.so)\n");
        }
        b"version" => write_str(1, b"FlairiumOS AirBase 0.2 - Rust no_std init/shell, AirLibc runtime, EmberKen kernel\n"),
        b"echo" => {
            let mut first = true;
            while let Some(a) = args.next() {
                if !first { write_str(1, b" "); }
                first = false;
                write_str(1, a);
            }
            write_str(1, b"\n");
        }
        b"cat" => match args.next() { Some(p) => do_cat(p), None => write_str(1, b"cat: missing file\n") },
        b"ls" => { let p = args.next().unwrap_or(b"/"); do_ls(p); }
        b"uname" => do_uname(),
        b"hostname" => { let u = uname(); write_str(1, field_str(&u.nodename)); write_str(1, b"\n"); }
        b"mounts" => do_cat(b"/proc/mounts"),
        b"airhello" => run_program(b"/usr/bin/airhello", &[]),
        b"/usr/bin/airhello" => run_program(b"/usr/bin/airhello", &[]),
        b"airhello_dyn" => run_program(b"/usr/bin/airhello_dyn", &[]),
        b"/usr/bin/airhello_dyn" => run_program(b"/usr/bin/airhello_dyn", &[]),
        b"airrust_dyn" => run_program(b"/usr/bin/airrust_dyn", &[]),
        b"/usr/bin/airrust_dyn" => run_program(b"/usr/bin/airrust_dyn", &[]),
        b"airjson_dyn" => run_program(b"/usr/bin/airjson_dyn", &[]),
        b"/usr/bin/airjson_dyn" => run_program(b"/usr/bin/airjson_dyn", &[]),
        b"poweroff" => power(0x4321fedc, b"poweroff"),
        b"reboot" => power(0x1234567, b"reboot"),
        b"exit" => return true,
        _ => {
            let mut rest: [&[u8]; 8] = [&[]; 8];
            let mut n = 0;
            while let Some(a) = args.next() { if n < rest.len() { rest[n] = a; n += 1; } }
            let mut buf = [0u8; 160];
            let mut found = false;
            if cmd.contains(&b'/') {
                if let Some(p) = copy_cstr(&mut buf, cmd) { run_program(p, &rest[..n]); found = true; }
            } else {
                for dir in [&b"/usr/bin/"[..], b"/bin/", b"/usr/sbin/", b"/sbin/"] {
                    let mut full = [0u8; 160];
                    let mut ok = true;
                    let mut len = 0usize;
                    for &b in dir.iter().chain(cmd.iter()) {
                        if len + 1 >= full.len() { ok = false; break; }
                        full[len] = b; len += 1;
                    }
                    if !ok { continue; }
                    full[len] = 0;
                    let p = &full[..=len];
                    let fd = unsafe { syscall3(SYS_OPEN, p.as_ptr() as usize, 0, 0) };
                    if fd >= 0 {
                        unsafe { syscall1(SYS_CLOSE, fd as usize); }
                        let mut pathbuf = [0u8; 160];
                        let path = copy_cstr(&mut pathbuf, p).unwrap();
                        run_program(path, &rest[..n]); found = true; break;
                    }
                }
            }
            if !found {
                write_str(1, b"airsh: unknown command '"); write_str(1, cmd); write_str(1, b"' (try help)\n");
            }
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
        loop {
            let mut ch = [0u8; 1];
            let n = read_stdin(&mut ch);
            if n <= 0 {
                if len == 0 { exit(0); }
                break;
            }
            let b = ch[0];
            if b == b'\r' || b == b'\n' { write_str(1, b"\n"); break; }
            if b == 0x7f || b == 0x08 {
                if len > 0 { len -= 1; write_str(1, b"\x08 \x08"); }
                continue;
            }
            if len < line.len() { line[len] = b; len += 1; write_str(1, &[b]); }
        }
        if execute(&line[..len]) { exit(0); }
    }
}
