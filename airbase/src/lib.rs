//! AirBase: FlairiumOS Rust `no_std` base userland primitives.
//!
//! No libc, no C, no Alpine. Every syscall is made directly with inline
//! x86_64 assembly against the Linux kernel ABI.
#![no_std]

use core::arch::{asm, global_asm};
use core::panic::PanicInfo;

global_asm!(
    ".section .text._start,\"ax\",@progbits",
    ".global _start",
    "_start:",
    "xor %ebp, %ebp",
    "mov %rsp, %rdi",
    "and $-16, %rsp",
    "call rust_main",
    "ud2",
    options(att_syntax)
);

#[panic_handler]
fn panic(_info: &PanicInfo) -> ! {
    let msg = b"airbase: panic\n";
    write_str(1, msg);
    exit(127)
}

#[inline(always)]
pub unsafe fn syscall0(n: usize) -> isize {
    let r: isize;
    asm!("syscall", inlateout("rax") n as isize => r, out("rcx") _, out("r11") _,
         options(nostack));
    r
}

#[inline(always)]
pub unsafe fn syscall1(n: usize, a1: usize) -> isize {
    let r: isize;
    asm!("syscall", inlateout("rax") n as isize => r, in("rdi") a1,
         out("rcx") _, out("r11") _, options(nostack));
    r
}

#[inline(always)]
pub unsafe fn syscall2(n: usize, a1: usize, a2: usize) -> isize {
    let r: isize;
    asm!("syscall", inlateout("rax") n as isize => r, in("rdi") a1, in("rsi") a2,
         out("rcx") _, out("r11") _, options(nostack));
    r
}

#[inline(always)]
pub unsafe fn syscall3(n: usize, a1: usize, a2: usize, a3: usize) -> isize {
    let r: isize;
    asm!("syscall", inlateout("rax") n as isize => r, in("rdi") a1, in("rsi") a2, in("rdx") a3,
         out("rcx") _, out("r11") _, options(nostack));
    r
}

#[inline(always)]
pub unsafe fn syscall4(n: usize, a1: usize, a2: usize, a3: usize, a4: usize) -> isize {
    let r: isize;
    asm!("syscall", inlateout("rax") n as isize => r, in("rdi") a1, in("rsi") a2, in("rdx") a3,
         in("r10") a4, out("rcx") _, out("r11") _, options(nostack));
    r
}

#[inline(always)]
pub unsafe fn syscall6(
    n: usize,
    a1: usize,
    a2: usize,
    a3: usize,
    a4: usize,
    a5: usize,
    a6: usize,
) -> isize {
    let r: isize;
    asm!("syscall", inlateout("rax") n as isize => r, in("rdi") a1, in("rsi") a2, in("rdx") a3,
         in("r10") a4, in("r8") a5, in("r9") a6, out("rcx") _, out("r11") _, options(nostack));
    r
}

pub const SYS_READ: usize = 0;
pub const SYS_WRITE: usize = 1;
pub const SYS_OPEN: usize = 2;
pub const SYS_CLOSE: usize = 3;
pub const SYS_NANOSLEEP: usize = 35;
pub const SYS_GETPID: usize = 39;
pub const SYS_FORK: usize = 57;
pub const SYS_EXECVE: usize = 59;
pub const SYS_EXIT: usize = 60;
pub const SYS_WAIT4: usize = 61;
pub const SYS_UNAME: usize = 63;
pub const SYS_GETUID: usize = 102;
pub const SYS_GETEUID: usize = 107;
pub const SYS_REBOOT: usize = 169;
pub const SYS_MOUNT: usize = 165;
pub const SYS_GETDENTS64: usize = 217;
pub const SYS_SETHOSTNAME: usize = 170;

pub fn write_str(fd: i32, s: &[u8]) {
    let mut off = 0;
    while off < s.len() {
        let r = unsafe { syscall3(SYS_WRITE, fd as usize, s.as_ptr().add(off) as usize, s.len() - off) };
        if r <= 0 {
            break;
        }
        off += r as usize;
    }
}

/// Write a fixed prefix plus bytes plus a suffix.
pub fn write_parts(fd: i32, parts: &[&[u8]]) {
    for p in parts {
        write_str(fd, p);
    }
}

pub fn cstr_len(p: *const u8) -> usize {
    let mut n = 0;
    unsafe {
        while *p.add(n) != 0 {
            n += 1;
        }
    }
    n
}

pub unsafe fn cstr_slice<'a>(p: *const u8) -> &'a [u8] {
    core::slice::from_raw_parts(p, cstr_len(p))
}

pub fn read_stdin(buf: &mut [u8]) -> isize {
    unsafe { syscall3(SYS_READ, 0, buf.as_mut_ptr() as usize, buf.len()) }
}

pub fn sleep_ms(ms: u64) {
    let ts: [isize; 2] = [(ms / 1000) as isize, ((ms % 1000) * 1_000_000) as isize];
    unsafe {
        syscall2(SYS_NANOSLEEP, ts.as_ptr() as usize, 0);
    }
}

pub fn exit(code: i32) -> ! {
    unsafe {
        syscall1(SYS_EXIT, code as usize);
    }
    loop {}
}

pub fn wait_pid(pid: i32, status: &mut i32) -> isize {
    unsafe { syscall4(SYS_WAIT4, pid as usize, status as *mut i32 as usize, 0, 0) }
}

pub fn fork() -> isize {
    unsafe { syscall0(SYS_FORK) }
}

/// execve with argv/envp arrays of NUL-terminated pointers.
pub unsafe fn execve(path: *const u8, argv: *const *const u8, envp: *const *const u8) -> isize {
    syscall3(SYS_EXECVE, path as usize, argv as usize, envp as usize)
}

/// Linux Utsname layout on x86_64: 6 fields of 65 bytes.
#[repr(C)]
pub struct Utsname {
    pub sysname: [u8; 65],
    pub nodename: [u8; 65],
    pub release: [u8; 65],
    pub version: [u8; 65],
    pub machine: [u8; 65],
    pub domainname: [u8; 65],
}

pub fn uname() -> Utsname {
    let mut u = Utsname {
        sysname: [0; 65],
        nodename: [0; 65],
        release: [0; 65],
        version: [0; 65],
        machine: [0; 65],
        domainname: [0; 65],
    };
    unsafe {
        syscall1(SYS_UNAME, &mut u as *mut Utsname as usize);
    }
    u
}

pub fn field_str(f: &[u8]) -> &[u8] {
    let mut n = 0;
    while n < f.len() && f[n] != 0 {
        n += 1;
    }
    &f[..n]
}

pub fn u64_to_dec(mut v: u64, out: &mut [u8; 20]) -> &[u8] {
    if v == 0 {
        out[0] = b'0';
        return &out[..1];
    }
    let mut i = 20;
    while v > 0 {
        i -= 1;
        out[i] = b'0' + (v % 10) as u8;
        v /= 10;
    }
    // Move to front.
    let len = 20 - i;
    for k in 0..len {
        out[k] = out[i + k];
    }
    &out[..len]
}

pub fn i32_to_dec(v: i32, out: &mut [u8; 20]) -> &[u8] {
    if v < 0 {
        let mut tmp = [0u8; 20];
        let n = u64_to_dec((-(v as i64)) as u64, &mut tmp);
        let nlen = n.len();
        out[0] = b'-';
        out[1..1 + nlen].copy_from_slice(&tmp[..nlen]);
        return &out[..1 + nlen];
    }
    u64_to_dec(v as u64, out)
}

/// Copy a Rust slice into a NUL-terminated stack buffer.
pub fn cbuf<'a>(buf: &'a mut [u8], s: &[u8]) -> &'a [u8] {
    let n = if s.len() >= buf.len() { buf.len() - 1 } else { s.len() };
    buf[..n].copy_from_slice(&s[..n]);
    buf[n] = 0;
    &buf[..n + 1]
}

/// Absolute path opened and read into `buf`. Returns bytes read, or -1.
pub fn read_file(path: &[u8], buf: &mut [u8]) -> isize {
    let mut c = [0u8; 128];
    let p = cbuf(&mut c, path);
    let fd = unsafe { syscall3(SYS_OPEN, p.as_ptr() as usize, 0, 0) };
    if fd < 0 {
        return -1;
    }
    let n = unsafe { syscall3(SYS_READ, fd as usize, buf.as_mut_ptr() as usize, buf.len()) };
    unsafe {
        syscall1(SYS_CLOSE, fd as usize);
    }
    n
}

/// List a directory, calling `f(name, type)` for every entry.
pub fn list_dir<F: FnMut(&[u8], u8)>(path: &[u8], mut f: F) -> isize {
    let mut c = [0u8; 256];
    // O_RDONLY | O_DIRECTORY (0x10000)
    let p = cbuf(&mut c, path);
    let fd = unsafe { syscall3(SYS_OPEN, p.as_ptr() as usize, 0x10000, 0) };
    if fd < 0 {
        return fd;
    }
    let mut buf = [0u8; 4096];
    loop {
        let n = unsafe { syscall3(SYS_GETDENTS64, fd as usize, buf.as_mut_ptr() as usize, buf.len()) };
        if n <= 0 {
            unsafe {
                syscall1(SYS_CLOSE, fd as usize);
            }
            return if n == 0 { 0 } else { n };
        }
        let mut off = 0usize;
        let n = n as usize;
        while off + 19 <= n {
            let reclen = u16::from_ne_bytes([buf[off + 16], buf[off + 17]]) as usize;
            if reclen == 0 || off + reclen > n {
                break;
            }
            let d_type = buf[off + 18];
            let name_start = off + 19;
            let mut len = 0;
            while name_start + len < off + reclen && buf[name_start + len] != 0 {
                len += 1;
            }
            let name = &buf[name_start..name_start + len];
            if name != b"." && name != b".." {
                f(name, d_type);
            }
            off += reclen;
        }
    }
}

pub fn print_dec(fd: i32, v: i32) {
    let mut b = [0u8; 20];
    let s = i32_to_dec(v, &mut b);
    write_str(fd, s);
}

pub fn print_u64(fd: i32, v: u64) {
    let mut b = [0u8; 20];
    let s = u64_to_dec(v, &mut b);
    write_str(fd, s);
}

pub fn startswith(s: &[u8], pre: &[u8]) -> bool {
    s.len() >= pre.len() && &s[..pre.len()] == pre
}

pub fn trim_cr(s: &mut [u8]) -> usize {
    let mut n = s.len();
    while n > 0 && (s[n - 1] == b'\n' || s[n - 1] == b'\r' || s[n - 1] == b' ') {
        n -= 1;
    }
    n
}

// Compiler-emitted memory intrinsics. Written in Rust with volatile accesses
// so LLVM cannot turn the loops back into calls to themselves.
#[no_mangle]
pub unsafe extern "C" fn memset(dst: *mut core::ffi::c_void, c: i32, n: usize) -> *mut core::ffi::c_void {
    let p = dst as *mut u8;
    let mut i = 0usize;
    while i < n {
        core::ptr::write_volatile(p.add(i), c as u8);
        i += 1;
    }
    dst
}

#[no_mangle]
pub unsafe extern "C" fn memcpy(dst: *mut core::ffi::c_void, src: *const core::ffi::c_void, n: usize) -> *mut core::ffi::c_void {
    let d = dst as *mut u8;
    let s = src as *const u8;
    let mut i = 0usize;
    while i < n {
        core::ptr::write_volatile(d.add(i), core::ptr::read_volatile(s.add(i)));
        i += 1;
    }
    dst
}

#[no_mangle]
pub unsafe extern "C" fn memmove(dst: *mut core::ffi::c_void, src: *const core::ffi::c_void, n: usize) -> *mut core::ffi::c_void {
    if (dst as usize) < (src as usize) {
        memcpy(dst, src, n)
    } else {
        let d = dst as *mut u8;
        let s = src as *const u8;
        let mut i = n;
        while i > 0 {
            i -= 1;
            core::ptr::write_volatile(d.add(i), core::ptr::read_volatile(s.add(i)));
        }
        dst
    }
}

#[no_mangle]
pub unsafe extern "C" fn memcmp(a: *const core::ffi::c_void, b: *const core::ffi::c_void, n: usize) -> i32 {
    let a = a as *const u8;
    let b = b as *const u8;
    let mut i = 0usize;
    while i < n {
        let x = core::ptr::read_volatile(a.add(i));
        let y = core::ptr::read_volatile(b.add(i));
        if x != y {
            return x as i32 - y as i32;
        }
        i += 1;
    }
    0
}

#[no_mangle]
pub unsafe extern "C" fn bcmp(a: *const core::ffi::c_void, b: *const core::ffi::c_void, n: usize) -> i32 {
    memcmp(a, b, n)
}
