//! flarium-initrd -- initramfs PID 1 in Rust for FlariumOS.
//!
//! Two modes, chosen from the kernel command line:
//!   * rootfstype=9p (KDE preview): load the 9p/DRM modules, mount the virtio
//!     9p share, switch root.
//!   * disk/ISO boot: load storage drivers, find the ext4 filesystem labelled
//!     flarium (or a release CD through a loop device), switch root.
//! In both modes it mounts the pseudo filesystems, starts Plymouth when
//! "splash" is on the command line, and execs /sbin/init in the new root.

use std::ffi::CString;
use std::fs;
use std::io::Write;
use std::os::unix::fs::FileTypeExt;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{Duration, Instant};

const LOOP_SET_FD: libc::c_ulong = 0x4C00;
const LOOP_CLR_FD: libc::c_ulong = 0x4C01;
const LOOP_SET_STATUS64: libc::c_ulong = 0x4C04;
const LO_FLAGS_READ_ONLY: u32 = 1;
const LO_FLAGS_PARTSCAN: u32 = 8;

#[repr(C)]
struct LoopInfo64 {
    lo_device: u64,
    lo_inode: u64,
    lo_rdevice: u64,
    lo_offset: u64,
    lo_sizelimit: u64,
    lo_number: u32,
    lo_encrypt_type: u32,
    lo_encrypt_key_size: u32,
    lo_flags: u32,
    lo_file_name: [u8; 64],
    lo_crypt_name: [u8; 64],
    lo_encrypt_key: [u8; 32],
    lo_init: [u64; 2],
}

fn cstr(s: &str) -> CString {
    CString::new(s).unwrap_or_else(|_| CString::new("").unwrap())
}

fn mkdir(path: &str) {
    let _ = fs::create_dir_all(path);
}

fn mount(src: &str, target: &str, fstype: &str, flags: libc::c_ulong, data: &str) -> bool {
    let s = cstr(src);
    let t = cstr(target);
    let f = cstr(fstype);
    let d = if data.is_empty() { None } else { Some(cstr(data)) };
    let dp = d.as_ref().map(|x| x.as_ptr()).unwrap_or(std::ptr::null());
    unsafe { libc::mount(s.as_ptr(), t.as_ptr(), f.as_ptr(), flags, dp as *const libc::c_void) == 0 }
}

fn umount(target: &str) -> bool {
    unsafe { libc::umount(cstr(target).as_ptr()) == 0 }
}

fn mknod(path: &str, mode: u32, major: u32, minor: u32) {
    let p = cstr(path);
    unsafe {
        libc::mknod(p.as_ptr(), mode as libc::mode_t, libc::makedev(major, minor));
    }
}

struct Log {
    splash: bool,
}

impl Log {
    fn say(&self, msg: &str) {
        let line = format!("FLARIUM-INIT: {}\n", msg);
        let mut wrote_console = false;
        if !self.splash {
            if let Ok(mut f) = fs::OpenOptions::new().write(true).open("/dev/console") {
                let _ = f.write_all(line.as_bytes());
                wrote_console = true;
            }
        }
        // When /dev/console already is ttyS0, writing /serial too would print
        // every line twice on the serial log.
        if !wrote_console {
            if let Ok(mut f) = fs::OpenOptions::new().append(true).open("/serial") {
                let _ = f.write_all(line.as_bytes());
            }
        }
    }
}

fn cmdline() -> String {
    fs::read_to_string("/proc/cmdline").unwrap_or_default()
}

fn cmdline_word(text: &str, key: &str) -> Option<String> {
    text.split_whitespace().find_map(|w| w.strip_prefix(&format!("{}=", key)).map(|s| s.to_string()))
}

fn mount_pseudo() {
    mkdir("/proc");
    mkdir("/sys");
    mkdir("/dev");
    mount("proc", "/proc", "proc", 0, "");
    mount("sysfs", "/sys", "sysfs", 0, "");
    if !mount("devtmpfs", "/dev", "devtmpfs", 0, "") {
        mount("tmpfs", "/dev", "tmpfs", 0, "");
        mknod("/dev/console", libc::S_IFCHR | 0o600, 5, 1);
        mknod("/dev/null", libc::S_IFCHR | 0o666, 1, 3);
    }
    mknod("/serial", libc::S_IFCHR | 0o600, 4, 64);
}

fn kver() -> String {
    if let Ok(entries) = fs::read_dir("/lib/modules") {
        let mut names: Vec<String> = entries
            .flatten()
            .filter_map(|e| e.file_name().into_string().ok())
            .collect();
        names.sort();
        if let Some(n) = names.into_iter().next() {
            return n;
        }
    }
    String::new()
}

struct Modules {
    root: PathBuf,
    dep: Vec<(String, Vec<String>)>,
}

impl Modules {
    fn new(kver: &str) -> Modules {
        let root = PathBuf::from(format!("/lib/modules/{}", kver));
        let mut dep = Vec::new();
        if let Ok(text) = fs::read_to_string(root.join("modules.dep")) {
            for line in text.lines() {
                if let Some((path, deps)) = line.split_once(':') {
                    dep.push((
                        path.trim().to_string(),
                        deps.split_whitespace().map(|s| s.to_string()).collect(),
                    ));
                }
            }
        }
        Modules { root, dep }
    }

    fn entry_for(&self, name: &str) -> Option<(String, Vec<String>)> {
        let file = if name.ends_with(".ko") { name.to_string() } else { format!("{}.ko", name) };
        for (path, deps) in &self.dep {
            let base = Path::new(path).file_name().and_then(|s| s.to_str()).unwrap_or("");
            if base == file || path == &file || path.ends_with(&format!("/{}", file)) {
                return Some((path.clone(), deps.clone()));
            }
        }
        None
    }

    fn find_file(&self, rel: &str) -> Option<PathBuf> {
        let p = self.root.join(rel);
        if p.is_file() {
            return Some(p);
        }
        let fixed = self.root.join("flarium").join(rel);
        if fixed.is_file() {
            return Some(fixed);
        }
        find_by_name(&self.root, Path::new(rel).file_name().and_then(|s| s.to_str()).unwrap_or(rel))
    }

    fn load_path(&self, path: &Path, params: &str) -> bool {
        use std::os::unix::io::AsRawFd;
        let Ok(f) = fs::File::open(path) else { return false };
        let p = cstr(params);
        let rc = unsafe { libc::syscall(libc::SYS_finit_module, f.as_raw_fd(), p.as_ptr(), 0) };
        rc == 0
    }

    fn load_named(&self, name: &str, loaded: &mut Vec<String>) -> bool {
        if loaded.iter().any(|x| x == name) {
            return true;
        }
        if let Some((path, deps)) = self.entry_for(name) {
            for d in &deps {
                let dep_name = Path::new(d).file_stem().and_then(|s| s.to_str()).unwrap_or(d);
                self.load_named(dep_name, loaded);
            }
            if let Some(full) = self.find_file(&path) {
                let ok = self.load_path(&full, "");
                if ok {
                    loaded.push(name.to_string());
                }
                return ok;
            }
        }
        if let Some(full) = self.find_file(&format!("{}.ko", name)) {
            let ok = self.load_path(&full, "");
            if ok {
                loaded.push(name.to_string());
            }
            return ok;
        }
        false
    }

    fn load_all(&self, loaded: &mut Vec<String>) {
        let names: Vec<String> = self
            .dep
            .iter()
            .filter_map(|(p, _)| Path::new(p).file_stem().and_then(|s| s.to_str()).map(|s| s.to_string()))
            .collect();
        for n in names {
            self.load_named(&n, loaded);
        }
    }
}

fn find_by_name(dir: &Path, name: &str) -> Option<PathBuf> {
    let entries = fs::read_dir(dir).ok()?;
    for entry in entries.flatten() {
        let path = entry.path();
        if path.is_dir() {
            if let Some(found) = find_by_name(&path, name) {
                return Some(found);
            }
        } else if path.file_name().and_then(|s| s.to_str()) == Some(name) {
            return Some(path);
        }
    }
    None
}

fn block_devices(prefixes: &[&str], limit: usize) -> Vec<String> {
    let mut out = Vec::new();
    if let Ok(entries) = fs::read_dir("/dev") {
        let mut names: Vec<String> = entries
            .flatten()
            .filter_map(|e| e.file_name().into_string().ok())
            .collect();
        names.sort();
        for name in names {
            if prefixes.iter().any(|p| name.starts_with(p)) {
                let path = format!("/dev/{}", name);
                if let Ok(meta) = fs::metadata(&path) {
                    if meta.file_type().is_block_device() {
                        out.push(path);
                        if out.len() >= limit {
                            break;
                        }
                    }
                }
            }
        }
    }
    out
}

fn gpt_partitions(path: &str) -> Vec<(u64, u64)> {
    use std::os::unix::fs::FileExt;
    let Ok(f) = fs::File::open(path) else { return Vec::new() };
    // Read from offset 0: a CD-ROM has 2048-byte logical blocks, so a pread
    // at byte 512 (the GPT header) is unaligned. The whole table is in the
    // first 64 KiB.
    let mut buf = vec![0u8; 65536];
    let mut got = 0usize;
    while got < buf.len() {
        match f.read_at(&mut buf[got..], got as u64) {
            Ok(0) => break,
            Ok(n) => got += n,
            Err(e) if e.kind() == std::io::ErrorKind::Interrupted => continue,
            Err(_) => break,
        }
    }
    if got < 512 + 92 || &buf[512..520] != b"EFI PART" {
        return Vec::new();
    }
    let hdr = &buf[512..512 + 92];
    let entries_lba = u64::from_le_bytes(hdr[72..80].try_into().unwrap()) as usize;
    let count = u32::from_le_bytes(hdr[80..84].try_into().unwrap());
    let esize = u32::from_le_bytes(hdr[84..88].try_into().unwrap()) as usize;
    if esize < 56 || count > 1024 {
        return Vec::new();
    }
    let base = entries_lba.saturating_mul(512);
    // xorriso gives appended partitions the Microsoft basic-data type GUID,
    // not Linux filesystem (0x83 is only the MBR type), so select by extent
    // and let the caller try ext4 on each candidate.
    let mut out = Vec::new();
    for i in 0..count as usize {
        let off = match base.checked_add(i.saturating_mul(esize)) {
            Some(v) => v,
            None => break,
        };
        if off + esize > got {
            break;
        }
        let e = &buf[off..off + esize];
        if e[0..16] == [0u8; 16] {
            continue;
        }
        let first = u64::from_le_bytes(e[32..40].try_into().unwrap());
        let last = u64::from_le_bytes(e[40..48].try_into().unwrap());
        if first > 0 && last >= first {
            out.push((first * 512, (last - first + 1) * 512));
        }
    }
    out
}
fn find_flarium_root(wanted: Option<&str>, log: &Log) -> Option<String> {
    let deadline = Instant::now() + Duration::from_secs(30);
    loop {
        let mut candidates = Vec::new();
        if let Some(w) = wanted {
            candidates.push(w.to_string());
        } else {
            candidates.extend(block_devices(&["vd", "sd", "nvme", "mmcblk"], 64));
        }
        for dev in &candidates {
            if !Path::new(dev).exists() {
                continue;
            }
            if mount(dev, "/newroot", "ext4", 0, "rw") {
                if Path::new("/newroot/etc/flarium-disk").exists() {
                    return Some(dev.clone());
                }
                log.say(&format!("{} is ext4 but not a Flarium root (no /etc/flarium-disk)", dev));
                umount("/newroot");
            }
        }
        if wanted.is_some() || Instant::now() >= deadline {
            break;
        }
        std::thread::sleep(Duration::from_secs(1));
    }
    // Release CD: the hybrid GPT puts the ext4 root partition inside the
    // image. Read that partition table and attach the root partition through
    // /dev/loop0 at its byte offset (partition scanning is not needed).
    for cd in block_devices(&["sr"], 8) {
        let parts = gpt_partitions(&cd);
        if parts.is_empty() {
            log.say(&format!("optical: {} has no GPT partition table", cd));
            continue;
        }
        for (idx, (offset, size)) in parts.into_iter().enumerate() {
            log.say(&format!(
                "optical: {} partition {} at offset {} ({} bytes) through a loop device",
                cd, idx + 1, offset, size
            ));
            let loop_path = "/dev/loop0";
            let lfd = unsafe { libc::open(cstr(loop_path).as_ptr(), libc::O_RDWR) };
            let cfd = unsafe { libc::open(cstr(&cd).as_ptr(), libc::O_RDONLY) };
            if lfd < 0 || cfd < 0 {
                if lfd >= 0 {
                    unsafe { libc::close(lfd) };
                }
                if cfd >= 0 {
                    unsafe { libc::close(cfd) };
                }
                log.say(&format!("optical: cannot open {} or {}", cd, loop_path));
                continue;
            }
            let ok_fd = unsafe { libc::ioctl(lfd, LOOP_SET_FD as _, cfd) } == 0;
            let mut info: LoopInfo64 = unsafe { std::mem::zeroed() };
            info.lo_offset = offset;
            info.lo_sizelimit = size;
            info.lo_flags = LO_FLAGS_READ_ONLY;
            let ok_status = ok_fd && unsafe { libc::ioctl(lfd, LOOP_SET_STATUS64 as _, &info) } == 0;
            unsafe {
                libc::close(cfd);
                libc::close(lfd);
            }
            if !ok_fd || !ok_status {
                log.say(&format!("optical: loop setup for {} failed", cd));
                continue;
            }
            // The loop device is read-only (CD media), so mount it read-only;
            // Flarium's live root expects that.
            if mount(loop_path, "/newroot", "ext4", libc::MS_RDONLY as libc::c_ulong, "") {
                if Path::new("/newroot/etc/flarium-disk").exists() {
                    // Live root: overlay a RAM upper on the read-only CD root,
                    // so the live system (Flair Store, user tools) is writable.
                    // Writes stay in RAM and are gone after a reboot.
                    let _ = fs::create_dir_all("/over/upper");
                    let _ = fs::create_dir_all("/over/work");
                    if mount(
                        "overlay",
                        "/newroot",
                        "overlay",
                        0,
                        "lowerdir=/newroot,upperdir=/over/upper,workdir=/over/work",
                    ) {
                        log.say("optical: live root is a RAM overlay on the read-only medium");
                    }
                    return Some(loop_path.to_string());
                }
                umount("/newroot");
            }
            if let Ok(f) = fs::OpenOptions::new().read(true).write(true).open(loop_path) {
                use std::os::unix::io::AsRawFd;
                unsafe {
                    libc::ioctl(f.as_raw_fd(), LOOP_CLR_FD as _, 0);
                }
            }
        }
    }
    None
}

fn chroot_run(root: &Path, prog: &str, args: &[&str]) -> bool {
    // fork + chroot + execve directly: Command::pre_exec with an absolute
    // program path did not run the binary inside the new root reliably.
    let root_c = cstr(&root.to_string_lossy());
    let prog_c = cstr(prog);
    let mut argv_c: Vec<std::ffi::CString> = Vec::new();
    argv_c.push(cstr(prog));
    for a in args {
        argv_c.push(cstr(a));
    }
    let mut argv_p: Vec<*const libc::c_char> = argv_c.iter().map(|c| c.as_ptr()).collect();
    argv_p.push(std::ptr::null());
    let env_c = [
        cstr("PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"),
        cstr("HOME=/root"),
        cstr("TERM=linux"),
    ];
    let mut env_p: Vec<*const libc::c_char> = env_c.iter().map(|c| c.as_ptr()).collect();
    env_p.push(std::ptr::null());
    let pid = unsafe { libc::fork() };
    if pid < 0 {
        return false;
    }
    if pid == 0 {
        unsafe {
            if libc::chroot(root_c.as_ptr()) != 0 || libc::chdir(cstr("/").as_ptr()) != 0 {
                libc::_exit(126);
            }
            let fd = libc::open(cstr("/dev/null").as_ptr(), libc::O_RDWR);
            if fd >= 0 {
                libc::dup2(fd, 0);
                libc::dup2(fd, 1);
                libc::dup2(fd, 2);
                if fd > 2 {
                    libc::close(fd);
                }
            }
            libc::execve(prog_c.as_ptr(), argv_p.as_ptr(), env_p.as_ptr());
            libc::_exit(127);
        }
    }
    let mut status: libc::c_int = 0;
    loop {
        let r = unsafe { libc::waitpid(pid, &mut status, 0) };
        if r == pid {
            break;
        }
        if r < 0 && std::io::Error::last_os_error().kind() != std::io::ErrorKind::Interrupted {
            return false;
        }
    }
    libc::WIFEXITED(status) && libc::WEXITSTATUS(status) == 0
}

fn start_splash(log: &mut Log) {
    if !log.splash {
        return;
    }
    let root = Path::new("/newroot");
    if !root.join("usr/sbin/plymouthd").exists() || !root.join("usr/bin/plymouth").exists() {
        log.splash = false;
        log.say("splash: plymouth is not in the root, nothing to draw");
        return;
    }
    mkdir("/newroot/run/plymouth");
    let started = chroot_run(
        root,
        "/usr/sbin/plymouthd",
        &["--mode=boot", "--pid-file=/run/plymouth/pid", "--daemonize"],
    );
    if started {
        std::thread::sleep(Duration::from_secs(1));
        let shown = chroot_run(root, "/usr/bin/plymouth", &["--show-splash"]);
        let pong = chroot_run(root, "/usr/bin/plymouth", &["--ping"]);
        if shown && pong {
            let theme = fs::read_to_string("/newroot/etc/plymouth/plymouthd.conf")
                .ok()
                .and_then(|t| {
                    t.lines().find_map(|l| l.strip_prefix("Theme=").map(|s| s.to_string()))
                })
                .unwrap_or_default();
            log.say(&format!("splash: plymouthd running, theme {}", theme));
            return;
        }
    }
    log.splash = false;
    let _ = chroot_run(root, "/usr/bin/plymouth", &["--quit"]);
    log.say("splash: plymouthd did not start (no DRM or framebuffer device)");
}

fn move_dir(old: &str, new: &str) -> bool {
    let o = cstr(old);
    let n = cstr(new);
    unsafe {
        libc::mount(o.as_ptr(), n.as_ptr(), std::ptr::null(), libc::MS_MOVE, std::ptr::null()) == 0
    }
}

fn handoff(kver: &str, log: &mut Log) -> ! {
    if fs::symlink_metadata("/newroot/sbin/init").is_err() {
        log.splash = false;
        log.say("FATAL: /sbin/init is missing");
        let _ = Command::new("/bin/sh").exec();
        loop {
            std::thread::sleep(Duration::from_secs(60));
        }
    }
    if log.splash {
        // Plymouth reads /proc, /sys and /dev after the move, so move them
        // first, start the splash, then chroot.
    }
    mkdir("/newroot/run");
    mkdir("/newroot/tmp");
    mount("tmpfs", "/newroot/run", "tmpfs", 0, "mode=755");
    mount("tmpfs", "/newroot/tmp", "tmpfs", 0, "mode=1777");
    let _ = move_dir("/proc", "/newroot/proc");
    let _ = move_dir("/sys", "/newroot/sys");
    let _ = move_dir("/dev", "/newroot/dev");
    mkdir("/newroot/dev/pts");
    mkdir("/newroot/dev/shm");
    mount("devpts", "/newroot/dev/pts", "devpts", 0, "");
    mount("tmpfs", "/newroot/dev/shm", "tmpfs", 0, "mode=1777");
    start_splash(log);
    log.say(&format!("handing over to {} userspace", kver));
    let _ = std::env::set_current_dir("/newroot");
    let dot = cstr(".");
    let slash = cstr("/");
    unsafe {
        if libc::chroot(dot.as_ptr()) != 0 || libc::chdir(slash.as_ptr()) != 0 {
            log.say("FATAL: chroot failed");
            std::process::exit(1);
        }
    }
    let err = Command::new("/sbin/init").exec();
    eprintln!("FLARIUM-INIT: FATAL: cannot exec /sbin/init: {}", err);
    let _ = Command::new("/bin/sh").exec();
    loop {
        std::thread::sleep(Duration::from_secs(60));
    }
}

fn main() {
    if std::env::args().any(|a| a == "--version" || a == "-v") {
        println!("{}", flarium_userland::version_line("flarium-initrd"));
        return;
    }
    unsafe {
        libc::umask(0o022);
    }
    mount_pseudo();
    let cmd = cmdline();
    let splash = cmd.split_whitespace().any(|w| w == "splash");
    let mut log = Log { splash };
    let kv = kver();
    log.say(&format!("{} initramfs PID 1 (Rust)", flarium_userland::version_line("flarium-initrd")));
    log.say(&format!("kernel modules: {}", kv));
    let mods = Modules::new(&kv);
    let mut loaded: Vec<String> = Vec::new();
    mkdir("/newroot");
    let ninep = cmd.contains("rootfstype=9p");

    if ninep {
        // virtio_pci/virtio_ring/virtio are built into EmberKen; only the
        // 9p, DRM and FUSE modules are loadable.
        let wanted = [
            "netfs", "9pnet", "9pnet_virtio", "9p", "ttm",
            "drm_ttm_helper", "drm_vram_helper", "bochs", "fuse",
        ];
        for m in wanted {
            if mods.load_named(m, &mut loaded) {
                log.say(&format!("loaded {}", m));
            } else if mods.find_file(&format!("{}.ko", m)).is_none() {
                log.say(&format!("no module file for {}", m));
            } else {
                log.say(&format!("insmod failed: {}", m));
            }
        }
        if !mount(
            "flarium",
            "/newroot",
            "9p",
            0,
            "trans=virtio,version=9p2000.L,msize=104857600",
        ) {
            log.splash = false;
            log.say("FATAL: 9p mount failed");
            let _ = Command::new("/bin/sh").exec();
            loop {
                std::thread::sleep(Duration::from_secs(60));
            }
        }
        log.say(&format!("root mounted, handing over to {} userspace", kv));
        handoff(&kv, &mut log);
    }

    let wanted_root = cmdline_word(&cmd, "flarium.root").filter(|r| r != "auto");
    log.say(&format!("root disk: {}", wanted_root.clone().unwrap_or_default()));
    let modules = [
        "ext4", "virtio_blk", "virtio_pci", "virtio_pci_legacy_dev", "virtio_pci_modern_dev",
        "ahci", "ata_piix", "sd_mod", "cdrom", "sr_mod", "loop", "isofs", "nvme",
        "usb-storage", "uas", "xhci-hcd", "ehci-pci", "ohci-pci", "uhci-hcd", "drm",
        "drm_kms_helper", "simpledrm", "bochs", "virtio-gpu",
    ];
    // loop defaults to max_part=0: load it with partitions enabled so a
    // release ISO's hybrid GPT exposes its root ext4 as /dev/loop0pN.
    let loop_loaded = if let Some((path, deps)) = mods.entry_for("loop") {
        for d in deps {
            let dep_name = Path::new(&d).file_stem().and_then(|s| s.to_str()).unwrap_or(&d);
            mods.load_named(dep_name, &mut loaded);
        }
        mods.find_file(&path).map(|full| mods.load_path(&full, "max_part=16")).unwrap_or(false)
    } else {
        mods.find_file("loop.ko")
            .map(|full| mods.load_path(&full, "max_part=16"))
            .unwrap_or(false)
    };
    if loop_loaded {
        loaded.push("loop".to_string());
    }
    let mut ok = if loop_loaded { 1 } else { 0 };
    for m in modules {
        if m == "loop" {
            continue;
        }
        if mods.load_named(m, &mut loaded) {
            ok += 1;
        }
    }
    log.say(&format!("drivers: {} of {} loaded", ok, modules.len()));
    // Give the disk a moment to appear.
    for _ in 0..3 {
        if !block_devices(&["vd", "sd", "nvme", "mmcblk"], 1).is_empty() {
            break;
        }
        std::thread::sleep(Duration::from_secs(1));
    }
    if block_devices(&["vd", "sd", "nvme", "mmcblk"], 1).is_empty() {
        log.say("no disk yet, loading every module in the initramfs");
        mods.load_all(&mut loaded);
        mods.load_all(&mut loaded);
    }
    let found = find_flarium_root(wanted_root.as_deref(), &log);
    let Some(found) = found else {
        log.splash = false;
        log.say("FATAL: no ext4 filesystem labelled flarium found");
        log.say("dropping to a shell on the console");
        let _ = Command::new("/bin/sh").exec();
        loop {
            std::thread::sleep(Duration::from_secs(60));
        }
    };
    log.say(&format!("root filesystem: {}", found));
    handoff(&kv, &mut log);
}
