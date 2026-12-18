// flarium-install.rs -- Rust installer engine (Alyshia: "Rust makes
// everything easier now"). Same contract as flarium-install (Python,
// kept as fallback/reference): plan / install --target-file / verify,
// Debian-installer basics in choices, GPT+ESP+ext4 into a regular file
// with no loop device and no root, real disks refuse without
// --confirm ERASE:<dev> and mounted/system disks always refuse.
// No external crates: builds with a bare rustc, offline, musl-friendly.
// Password hashing shells out to openssl passwd -6 (then python3 crypt);
// empty password = no password, said out loud in the plan.
use std::collections::BTreeMap;
use std::convert::TryInto;
use std::fs;
use std::io::{Read, Seek, SeekFrom, Write};
use std::os::unix::fs::{FileTypeExt, PermissionsExt};
use std::path::Path;
use std::process::{exit, Command};

const SECTOR: u64 = 512;
const ESP_MIB: u64 = 512;

fn die(m: &str) -> ! { eprintln!("flarium-install: {m}"); exit(1) }

fn live_setup_log() -> Option<String> {
    let mut paths: Vec<String> = Vec::new();
    if let Ok(p) = std::env::var("FLARIUM_SETUP_LOG") {
        if !p.is_empty() && p != "/dev/null" { paths.push(p); }
    }
    for p in ["/var/log/flarium-setup.log", "/tmp/flarium-setup.log"] {
        if !paths.iter().any(|x| x.as_str() == p) { paths.push(p.to_string()); }
    }
    paths.into_iter().find(|p| Path::new(p).is_file())
}

fn copy_setup_log(root: &Path) -> bool {
    let src = match live_setup_log() {
        Some(s) => s,
        None => {
            println!("setup log: no live setup log found at /var/log/flarium-setup.log or /tmp/flarium-setup.log; nothing copied");
            return false;
        }
    };
    let dir = root.join("var/log");
    if let Err(e) = fs::create_dir_all(&dir) {
        die(&format!("cannot create target /var/log: {e}"));
    }
    let dst = dir.join("flarium-setup.log");
    if let Err(e) = fs::copy(&src, &dst) {
        die(&format!("cannot copy live setup log {src} to target /var/log/flarium-setup.log: {e}"));
    }
    let _ = fs::set_permissions(&dst, fs::Permissions::from_mode(0o644));
    println!("setup log: copied live setup log {src} to target /var/log/flarium-setup.log");
    true
}

// ---------- tiny choices-JSON reader (known keys only) ----------
fn jstr(j: &str, key: &str) -> Option<String> {
    let pat = format!("\"{key}\"");
    let i = j.find(&pat)? + pat.len();
    let rest = j[i..].trim_start().strip_prefix(':')?.trim_start();
    let rest = rest.strip_prefix('"')?;
    let mut out = String::new(); let mut esc = false;
    for ch in rest.chars() {
        if esc { out.push(match ch { 'n' => '\n', 't' => '\t', c => c }); esc = false; }
        else if ch == '\\' { esc = true; }
        else if ch == '"' { return Some(out); }
        else { out.push(ch); }
    }
    None
}
fn jbool_in(j: &str, obj: &str, key: &str) -> bool {
    // look inside "obj": { ... "key": true ... }
    if let Some(i) = j.find(&format!("\"{obj}\"")) {
        if let Some(open) = j[i..].find('{') {
            let seg = &j[i + open..];
            let end = seg.find('}').unwrap_or(seg.len());
            let seg = &seg[..end];
            if let Some(k) = seg.find(&format!("\"{key}\"")) {
                return seg[k..].contains("true")
                    && seg[k..].find("true").unwrap_or(99)
                        < seg[k..].find("false").unwrap_or(99);
            }
        }
    }
    false
}
fn jarr(j: &str, key: &str) -> Vec<String> {
    let mut out = vec![];
    if let Some(i) = j.find(&format!("\"{key}\"")) {
        if let Some(open) = j[i..].find('[') {
            let seg = &j[i + open..];
            let seg = &seg[..seg.find(']').unwrap_or(seg.len())];
            let mut cur = String::new(); let mut inq = false; let mut esc = false;
            for ch in seg.chars() {
                if esc { if inq { cur.push(ch); } esc = false; }
                else if ch == '\\' { esc = true; }
                else if ch == '"' {
                    if inq { out.push(cur.clone()); cur.clear(); }
                    inq = !inq;
                } else if inq { cur.push(ch); }
            }
        }
    }
    out
}

#[derive(Clone)]
struct Choices {
    username: String, display: String, password: String, root_password: String,
    desktop: String, runtimes: BTreeMap<String, bool>, language: String,
    keyboard: String, hostname: String, timezone: String, mirror: String,
    partition: String, bootloader: String, software: Vec<String>,
    wifi_ssid: String, net_mode: String,
}
impl Choices {
    fn load(path: Option<&str>) -> Choices {
        let j = path.map(|p| fs::read_to_string(p)
            .unwrap_or_else(|e| die(&format!("cannot read choices: {e}"))))
            .unwrap_or_default();
        let g = |k: &str, d: &str| jstr(&j, k).unwrap_or_else(|| d.into());
        let mut runtimes = BTreeMap::new();
        for r in ["android", "windows", "macos"] {
            runtimes.insert(r.into(), jbool_in(&j, "runtimes", r));
        }
        if !j.contains("\"runtimes\"") { runtimes.insert("android".into(), true); }
        let c = Choices {
            username: g("username", "flarium"),
            display: g("display_name", &g("username", "flarium")),
            password: g("password", ""), root_password: g("root_password", ""),
            desktop: g("desktop", "light"), runtimes,
            language: g("language", "en_US.UTF-8"), keyboard: g("keyboard", "us"),
            hostname: g("hostname", "flarium"),
            timezone: g("timezone", "America/Chicago"),
            mirror: g("mirror", "github:OpenFiddles/Flairium-KDE@main"),
            partition: g("partition", "guided-whole-disk"),
            bootloader: g("bootloader", "grub-efi"),
            software: jarr(&j, "software"),
            wifi_ssid: g("wifi_ssid", ""), net_mode: g("mode", "dhcp"),
        };
        c.validate(); c
    }
    fn validate(&self) {
        if !["mobile", "light", "full", "minimal"].contains(&self.desktop.as_str()) {
            die(&format!("unknown desktop {:?}", self.desktop));
        }
        let u = &self.username;
        if u.is_empty() || u.len() > 32
            || !u.chars().next().unwrap().is_ascii_lowercase()
            || !u.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit()
                                   || c == '-' || c == '_')
            || ["root", "daemon", "nobody"].contains(&u.as_str()) {
            die(&format!("bad username {u:?}"));
        }
        if !self.hostname.chars().all(|c| c.is_ascii_lowercase()
                || c.is_ascii_digit() || c == '-')
            || self.hostname.starts_with('-') || self.hostname.ends_with('-')
            || self.hostname.is_empty() {
            die(&format!("bad hostname {:?}", self.hostname));
        }
        if !["guided-whole-disk", "manual"].contains(&self.partition.as_str()) {
            die("partition must be guided-whole-disk or manual");
        }
        if !["grub-efi", "grub-bios", "none"].contains(&self.bootloader.as_str()) {
            die("bootloader must be grub-efi, grub-bios or none");
        }
        let m = self.mirror.as_str();
        if !(m.starts_with("https://") || m.starts_with("http://")
             || m.starts_with("github:") || m.starts_with("gitlab:")
             || m.starts_with("bitbucket:") || m.starts_with("file:")) {
            die("mirror must be an AirCake index (github:, gitlab:, bitbucket:, file:) or an http(s) URL");
        }
    }
    fn payloads(&self) -> Vec<String> {
        let mut q = vec![match self.desktop.as_str() {
            "mobile" => "desktop-mobile", "light" => "desktop-xfce",
            "full" => "desktop-plasma-flair", _ => "desktop-tui" }.to_string()];
        for (k, on) in &self.runtimes {
            if *on { q.push(format!("{k}-runtime")); }
        }
        for s in &self.software { if !q.contains(s) { q.push(s.clone()); } }
        q
    }
    fn plan(&self, target: &str, size: u64) -> String {
        let pw = if self.password.is_empty() {
            "NO PASSWORD (empty: anyone with the machine can sign in)"
        } else { "password set (hashed into target shadow)" };
        let rts: Vec<&str> = self.runtimes.iter()
            .filter(|(_, on)| **on).map(|(k, _)| k.as_str()).collect();
        format!(
"target        {target}  ({:.1} GiB)\n\
layout        GPT: 1 MiB BIOS boot + 512 MiB EFI (FAT32) + rest ext4 LABEL=flarium\n\
copy          base system (EmberKen + AirBase userland + cage + AirCake)\n\
user          {} ({}), wheel+doas, {pw}\n\
desktop       {}  -> payload {}\n\
runtimes      airpacket (always){}\n\
payloads      {} (from medium if bundled, else first-boot download queue)\n\
autek         later (local account only; never required)\n\
language      {}  keyboard {}\n\
network       {}{}\n\
hostname      {}  timezone {}\n\
mirror        {}\n\
partition     {}{}\n\
root          {}\n\
software      {}\n\
bootloader    {}",
            size as f64 / 1073741824.0, self.username, self.display,
            self.desktop, self.payloads()[0],
            rts.iter().map(|r| format!(", {r}")).collect::<String>(),
            self.payloads().join(", "), self.language, self.keyboard,
            self.net_mode,
            if self.wifi_ssid.is_empty() { String::new() }
            else { format!(" wifi {:?} (password asked on device, never stored in choices)", self.wifi_ssid) },
            self.hostname, self.timezone, self.mirror, self.partition,
            if self.partition == "manual" {
                " (manual layout is recorded; guided execution only today)" } else { "" },
            if self.root_password.is_empty() {
                "no root password (locked; doas via wheel)" } else { "root password set (hashed)" },
            if self.software.is_empty() { "base only".into() }
            else { self.software.join(", ") },
            self.bootloader)
    }
}

// ---------- GPT ----------
fn crc32(data: &[u8]) -> u32 {
    let mut crc = 0xFFFF_FFFFu32;
    for &b in data {
        crc ^= b as u32;
        for _ in 0..8 {
            crc = if crc & 1 != 0 { (crc >> 1) ^ 0xEDB8_8320 } else { crc >> 1 };
        }
    }
    !crc
}
const T_BIOS: [u8; 16] = [72,97,104,33,73,100,111,110,116,78,101,101,100,69,70,73];
const T_ESP: [u8; 16] = [40,115,42,193,31,248,210,17,186,75,0,160,201,62,201,59];
const T_LINUX: [u8; 16] = [175,61,198,15,131,132,114,71,142,121,61,105,216,71,125,228];
const U_BIOS: [u8; 16] = [85,238,48,7,141,219,99,95,163,64,74,226,211,113,227,47];
const U_ESP: [u8; 16] = [6,215,159,94,173,130,15,93,172,41,120,159,240,77,78,143];
const U_ROOT: [u8; 16] = [142,229,217,138,244,160,128,80,170,50,218,35,200,33,19,146];
const U_DISK: [u8; 16] = [4,229,167,83,183,99,96,95,142,127,219,1,208,13,73,223];

fn entry(t: [u8; 16], u: [u8; 16], name: &str, first: u64, last: u64) -> [u8; 128] {
    let mut e = [0u8; 128];
    e[..16].copy_from_slice(&t); e[16..32].copy_from_slice(&u);
    e[32..40].copy_from_slice(&first.to_le_bytes());
    e[40..48].copy_from_slice(&last.to_le_bytes());
    for (i, ch) in name.encode_utf16().enumerate() {
        e[56 + i * 2..58 + i * 2].copy_from_slice(&ch.to_le_bytes());
    }
    e
}
struct Layout { esp_lba: u64, esp_sectors: u64, root_lba: u64, root_sectors: u64 }
fn write_gpt(f: &mut fs::File, total: u64) -> Layout {
    let esp_lba = 4096u64; let esp_n = ESP_MIB * 2048;
    let root_lba = esp_lba + esp_n; let root_last = total - 2048 - 1;
    if root_last <= root_lba { die("target too small for 512 MiB ESP + root"); }
    let mut entries = vec![0u8; 128 * 128];
    entries[..128].copy_from_slice(&entry(T_BIOS, U_BIOS, "BIOS boot", 2048, 4095));
    entries[128..256].copy_from_slice(
        &entry(T_ESP, U_ESP, "EFI system", esp_lba, esp_lba + esp_n - 1));
    entries[256..384].copy_from_slice(
        &entry(T_LINUX, U_ROOT, "flarium", root_lba, root_last));
    let crc = crc32(&entries);
    let header = |my: u64, alt: u64, elba: u64| -> [u8; 512] {
        let mut h = [0u8; 512];
        h[..8].copy_from_slice(b"EFI PART");
        h[8..12].copy_from_slice(&0x0001_0000u32.to_le_bytes());
        h[12..16].copy_from_slice(&92u32.to_le_bytes());
        h[24..32].copy_from_slice(&my.to_le_bytes());
        h[32..40].copy_from_slice(&alt.to_le_bytes());
        h[40..48].copy_from_slice(&34u64.to_le_bytes());
        h[48..56].copy_from_slice(&(total - 34).to_le_bytes());
        h[56..72].copy_from_slice(&U_DISK);
        h[72..80].copy_from_slice(&elba.to_le_bytes());
        h[80..84].copy_from_slice(&128u32.to_le_bytes());
        h[84..88].copy_from_slice(&128u32.to_le_bytes());
        h[88..92].copy_from_slice(&crc.to_le_bytes());
        let c = crc32(&h[..92]);
        h[16..20].copy_from_slice(&c.to_le_bytes());
        h
    };
    let mut put = |off: u64, data: &[u8]| {
        f.seek(SeekFrom::Start(off)).unwrap();
        f.write_all(data).unwrap();
    };
    // Protective MBR with the 0xEE entry and 55AA boot signature, the same
    // shape scripts/mkgpt.py and the Python installer write.
    let mut mbr = [0u8; 512];
    mbr[446] = 0x00;
    mbr[447..450].copy_from_slice(&[0x00, 0x02, 0x00]);
    mbr[450] = 0xEE;
    mbr[451..454].copy_from_slice(&[0xFF, 0xFF, 0xFF]);
    mbr[454..458].copy_from_slice(&1u32.to_le_bytes());
    let span = (total - 1).min(0xFFFF_FFFF) as u32;
    mbr[458..462].copy_from_slice(&span.to_le_bytes());
    mbr[510..512].copy_from_slice(&[0x55, 0xAA]);
    put(0, &mbr);
    put(SECTOR, &header(1, total - 1, 2));
    put(2 * SECTOR, &entries);
    let alt_entries = total - 1 - 32;
    put(alt_entries * SECTOR, &entries);
    put((total - 1) * SECTOR, &header(total - 1, 1, alt_entries));
    Layout { esp_lba, esp_sectors: esp_n, root_lba,
             root_sectors: root_last - root_lba + 1 }
}
fn read_gpt(path: &Path) -> Vec<(String, u64, u64)> {
    let mut f = fs::File::open(path).unwrap_or_else(|e| die(&format!("{e}")));
    let mut hdr = [0u8; 512];
    f.seek(SeekFrom::Start(SECTOR)).unwrap(); f.read_exact(&mut hdr).unwrap();
    if &hdr[..8] != b"EFI PART" { die("no GPT header"); }
    let elba = u64::from_le_bytes(hdr[72..80].try_into().unwrap());
    let mut raw = vec![0u8; 128 * 128];
    f.seek(SeekFrom::Start(elba * SECTOR)).unwrap(); f.read_exact(&mut raw).unwrap();
    let mut parts = vec![];
    for i in 0..128 {
        let e = &raw[i * 128..(i + 1) * 128];
        if e[..16].iter().all(|b| *b == 0) { continue; }
        let first = u64::from_le_bytes(e[32..40].try_into().unwrap());
        let last = u64::from_le_bytes(e[40..48].try_into().unwrap());
        let name: String = e[56..128].chunks(2)
            .map(|c| u16::from_le_bytes([c[0], c[1]]))
            .take_while(|c| *c != 0)
            .filter_map(|c| char::from_u32(c as u32)).collect();
        parts.push((name, first, last));
    }
    parts
}

// ---------- staging ----------
fn copy_tree(src: &Path, dst: &Path) {
    let md = fs::symlink_metadata(src).unwrap();
    if md.file_type().is_symlink() {
        let t = fs::read_link(src).unwrap();
        let _ = std::os::unix::fs::symlink(&t, dst);
    } else if md.is_dir() {
        fs::create_dir_all(dst).unwrap();
        for e in fs::read_dir(src).unwrap().flatten() {
            if ["proc", "sys", "dev", "run", "tmp", "mnt", "media", "lost+found"]
                .contains(&e.file_name().to_string_lossy().as_ref()) { continue; }
            copy_tree(&e.path(), &dst.join(e.file_name()));
        }
    } else {
        fs::copy(src, dst).unwrap();
        let _ = fs::set_permissions(dst,
            fs::Permissions::from_mode(md.permissions().mode()));
    }
}
fn upsert(stage: &Path, rel: &str, key: &str, line: &str) {
    let p = stage.join(rel);
    fs::create_dir_all(p.parent().unwrap()).unwrap();
    let old = fs::read_to_string(&p).unwrap_or_default();
    let mut lines: Vec<&str> = old.lines()
        .filter(|l| !l.starts_with(&format!("{key}:"))).collect();
    lines.push(line);
    fs::write(&p, lines.join("\n") + "\n").unwrap();
}
fn hash_password(pw: &str) -> String {
    // openssl passwd -6, then python3 crypt; never log the password.
    let salt: String = format!("{:016x}", std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos() as u64
        ^ (std::process::id() as u64) << 32);
    for cmd in [vec!["openssl", "passwd", "-6", "-salt", &salt, pw],
                vec!["python3", "-c",
                     "import crypt,sys;print(crypt.crypt(sys.argv[1],'$6$'+sys.argv[2]+'$'))",
                     pw, &salt]] {
        if let Ok(o) = Command::new(cmd[0]).args(&cmd[1..]).output() {
            let s = String::from_utf8_lossy(&o.stdout).trim().to_string();
            if o.status.success() && s.starts_with("$6$") { return s; }
        }
    }
    die("no password hasher (openssl/python3); refusing to store plaintext")
}
fn stage(c: &Choices, source: &Path, dir: &Path) {
    fs::create_dir_all(dir).unwrap();
    if source.is_dir() {
        for e in fs::read_dir(source).unwrap().flatten() {
            if ["proc", "sys", "dev", "run", "tmp", "mnt", "media", "lost+found"]
                .contains(&e.file_name().to_string_lossy().as_ref()) { continue; }
            copy_tree(&e.path(), &dir.join(e.file_name()));
        }
    }
    for d in ["proc", "sys", "dev", "run", "tmp", "etc/flarium", "etc/aircake",
              "etc/network", "var/lib/flarium", "boot/efi"] {
        fs::create_dir_all(dir.join(d)).unwrap();
    }
    fs::create_dir_all(dir.join("home").join(&c.username)).unwrap();
    let _ = fs::set_permissions(dir.join("tmp"), fs::Permissions::from_mode(0o1777));
    let disp = c.display.replace(':', " ");
    upsert(dir, "etc/passwd", &c.username,
           &format!("{}:x:1000:1000:{disp}:/home/{}:/bin/sh", c.username, c.username));
    upsert(dir, "etc/group", &c.username, &format!("{}:x:1000:", c.username));
    // wheel membership
    let gp = dir.join("etc/group");
    let g = fs::read_to_string(&gp).unwrap_or_default();
    let mut gl: Vec<String> = g.lines().map(|s| s.to_string()).collect();
    let mut found = false;
    for l in gl.iter_mut() {
        if l.starts_with("wheel:") {
            found = true;
            let parts: Vec<&str> = l.split(':').collect();
            let mut members: Vec<&str> = parts.get(3)
                .map(|m| m.split(',').filter(|x| !x.is_empty()).collect())
                .unwrap_or_default();
            if !members.contains(&c.username.as_str()) { members.push(&c.username); }
            *l = format!("{}:{}:{}:{}", parts[0], parts[1], parts[2], members.join(","));
        }
    }
    if !found { gl.push(format!("wheel:x:10:{}", c.username)); }
    fs::write(&gp, gl.join("\n") + "\n").unwrap();

    let shadow = if c.password.is_empty() { String::new() }
                 else { hash_password(&c.password) };
    upsert(dir, "etc/shadow", &c.username,
           &format!("{}:{shadow}:20000:0:99999:7:::", c.username));
    if !c.root_password.is_empty() {
        let h = hash_password(&c.root_password);
        upsert(dir, "etc/shadow", "root", &format!("root:{h}:20000:0:99999:7:::"));
    }
    let _ = fs::set_permissions(dir.join("etc/shadow"),
                                 fs::Permissions::from_mode(0o600));
    let w = |rel: &str, body: String| {
        let p = dir.join(rel);
        fs::create_dir_all(p.parent().unwrap()).unwrap();
        fs::write(p, body).unwrap();
    };
    w("etc/hostname", format!("{}\n", c.hostname));
    w("etc/locale.conf", format!("LANG={}\n", c.language));
    w("etc/vconsole.conf", format!("KEYMAP={}\n", c.keyboard));
    w("etc/timezone", format!("{}\n", c.timezone));
    if dir.join("usr/share/zoneinfo").join(&c.timezone).exists() {
        let lt = dir.join("etc/localtime");
        let _ = fs::remove_file(&lt);
        let _ = std::os::unix::fs::symlink(
            format!("/usr/share/zoneinfo/{}", c.timezone), &lt);
    }
    // The package source is an AirCake index, not an Alpine mirror. Keep any
    // trusted keys and source settings already in /etc/aircake.conf; only the
    // main index line changes.
    let ac = dir.join("etc/aircake.conf");
    let mut ac_lines: Vec<String> = fs::read_to_string(&ac).unwrap_or_default()
        .lines().map(|l| l.to_string())
        .filter(|l| !l.trim_start().starts_with("index =")
                 && !l.trim_start().starts_with("index="))
        .collect();
    ac_lines.push(format!("index = {}", c.mirror.trim()));
    w("etc/aircake.conf", ac_lines.join("\n") + "\n");
    w("etc/network/interfaces", format!(
        "auto lo\niface lo inet loopback\n\nauto eth0\niface eth0 inet {}\n",
        if c.net_mode == "static" { "static" } else { "dhcp" }));
    if !c.wifi_ssid.is_empty() {
        w("etc/flarium/wifi-ssid.txt", format!("{}\n", c.wifi_ssid));
    }
    w("etc/fstab", "LABEL=flarium / ext4 defaults 0 1\n\
                    LABEL=FLARIUMESP /boot/efi vfat umask=0077 0 2\n".into());
    let rts: Vec<String> = std::iter::once("airpacket".to_string())
        .chain(c.runtimes.iter().filter(|(_, on)| **on).map(|(k, _)| k.clone()))
        .collect();
    w("etc/flarium/setup.conf", format!(
        "DESKTOP_PROFILE={}\nRUNTIMES={}\nUSERNAME={}\nDISPLAY_NAME={disp}\n\
         ACCOUNT=local\nLANGUAGE={}\nKEYBOARD={}\nHOSTNAME={}\nTIMEZONE={}\n\
         MIRROR={}\nPARTITION={}\nBOOTLOADER={}\nDONE=1\n",
        c.desktop, rts.join(","), c.username, c.language, c.keyboard,
        c.hostname, c.timezone, c.mirror, c.partition, c.bootloader));
    w("var/lib/flarium/payload-queue.txt", c.payloads().join("\n") + "\n");
    if c.bootloader != "none" {
        w("boot/grub/grub.cfg", r#"# Flybuc - the FlairiumOS bootloader (based on GNU GRUB, GPLv3).
# Installed by flarium-install. Boots the target's /boot/vmlinuz-ember and
# /boot/flarium-initramfs.gz, with root found by LABEL=flarium.
set flybuc_version="0.1"
set timeout=8
set default=0

set gfxmode=auto
set gfxpayload=keep
insmod all_video
insmod gfxterm
insmod font
insmod png
if loadfont ($root)/boot/grub/unicode.pf2; then
    terminal_output gfxterm serial
    if [ -f ($root)/boot/grub/themes/flarium/theme.txt ]; then
        insmod gfxmenu
        set theme=($root)/boot/grub/themes/flarium/theme.txt
    fi
fi
export theme

menuentry "Start FlariumOS" --class flarium {
    linux /boot/vmlinuz-ember flarium.root=auto root=LABEL=flarium quiet splash console=tty0 console=ttyS0,115200 rw
    initrd /boot/flarium-initramfs.gz
}

submenu "Desktop profile for this boot" --class full {
    menuentry "Full - KDE Plasma" --class full {
        linux /boot/vmlinuz-ember flarium.root=auto root=LABEL=flarium flarium.profile=full quiet splash console=tty0 console=ttyS0,115200 rw
        initrd /boot/flarium-initramfs.gz
    }
    menuentry "Light - Xfce" --class light {
        linux /boot/vmlinuz-ember flarium.root=auto root=LABEL=flarium flarium.profile=light quiet splash console=tty0 console=ttyS0,115200 rw
        initrd /boot/flarium-initramfs.gz
    }
    menuentry "Minimal - text desktop" --class minimal {
        linux /boot/vmlinuz-ember flarium.root=auto root=LABEL=flarium flarium.profile=minimal quiet splash console=tty0 console=ttyS0,115200 rw
        initrd /boot/flarium-initramfs.gz
    }
    menuentry "Mobile - Plasma Mobile" --class mobile {
        linux /boot/vmlinuz-ember flarium.root=auto root=LABEL=flarium flarium.profile=mobile flarium.orientation=portrait quiet splash console=tty0 console=ttyS0,115200 rw
        initrd /boot/flarium-initramfs.gz
    }
    menuentry "Landscape desktop" --class full {
        linux /boot/vmlinuz-ember flarium.root=auto root=LABEL=flarium flarium.orientation=landscape quiet splash console=tty0 console=ttyS0,115200 rw
        initrd /boot/flarium-initramfs.gz
    }
}

menuentry "FlariumOS (EmberKen kernel)" --class emberken {
    linux /boot/vmlinuz-ember flarium.root=auto root=LABEL=flarium quiet splash console=tty0 console=ttyS0,115200 rw
    initrd /boot/flarium-initramfs.gz
}

menuentry "About Flybuc" --class flybuc {
    echo "Flybuc $flybuc_version - the FlairiumOS bootloader"
    echo "Based on GNU GRUB, free software under the GNU GPLv3."
    echo "Source and licence notices: /boot/flybuc/ on this disk,"
    echo "docs/bootloader.md in the FlairiumOS repository."
    sleep 8
}

menuentry "FlariumOS safe mode" --class safe {
    linux /boot/vmlinuz-ember flarium.root=auto root=LABEL=flarium flarium.safe=1 quiet splash console=tty0 console=ttyS0,115200 rw
    initrd /boot/flarium-initramfs.gz
}
"#.into());
    }
}

// ---------- install / verify ----------
fn run(cmd: &[&str]) {
    println!("  $ {}", cmd.join(" "));
    let o = Command::new(cmd[0]).args(&cmd[1..]).output()
        .unwrap_or_else(|e| die(&format!("{}: {e}", cmd[0])));
    if !o.status.success() {
        die(&format!("{} failed: {}", cmd[0],
                     String::from_utf8_lossy(&o.stderr).trim()));
    }
}
fn which(p: &str) -> bool {
    std::env::var("PATH").unwrap_or_default().split(':')
        .any(|d| Path::new(d).join(p).exists())
}
fn sparse_write(target: &mut fs::File, img: &Path, lba: u64) {
    let mut src = fs::File::open(img).unwrap();
    let mut buf = vec![0u8; 1024 * 1024];
    let mut off = lba * SECTOR;
    loop {
        let n = src.read(&mut buf).unwrap();
        if n == 0 { break; }
        if buf[..n].iter().any(|b| *b != 0) {
            target.seek(SeekFrom::Start(off)).unwrap();
            target.write_all(&buf[..n]).unwrap();
        }
        off += n as u64;
    }
}
fn install_file(c: &Choices, target: &Path, size: u64, source: &Path) -> i32 {
    if let Ok(md) = fs::metadata(target) {
        if md.file_type().is_block_device() {
            die("--target-file is a block device; use --target with --confirm");
        }
    }
    println!("{}", c.plan(&target.display().to_string(), size));
    let td = std::env::temp_dir().join(format!("flarium-install-{}", std::process::id()));
    let _ = fs::remove_dir_all(&td); fs::create_dir_all(&td).unwrap();
    println!("copy: staging base system...");
    stage(c, source, &td.join("root"));
    let _ = copy_setup_log(&td.join("root"));
    let mut f = fs::File::create(target).unwrap();
    f.set_len(size).unwrap();
    let lay = write_gpt(&mut f, size / SECTOR);
    println!("partition: GPT written (ESP {ESP_MIB} MiB @LBA {}, root {} MiB @LBA {})",
             lay.esp_lba, lay.root_sectors * SECTOR / 1048576, lay.root_lba);
    let esp_img = td.join("esp.img");
    fs::File::create(&esp_img).unwrap().set_len(lay.esp_sectors * SECTOR).unwrap();
    let esp_state = if which("mkfs.vfat") {
        run(&["mkfs.vfat", "-F", "32", "-n", "FLARIUMESP",
              esp_img.to_str().unwrap()]);
        "FAT32 formatted"
    } else { "NOT formatted (mkfs.vfat missing on this host)" };
    let root_img = td.join("root.img");
    fs::File::create(&root_img).unwrap().set_len(lay.root_sectors * SECTOR).unwrap();
    if !which("mke2fs") { die("mke2fs not found (e2fsprogs); cannot build ext4 root"); }
    run(&["mke2fs", "-t", "ext4", "-L", "flarium", "-d",
          td.join("root").to_str().unwrap(), "-F", "-q", root_img.to_str().unwrap()]);
    if which("debugfs") {
        for field in ["uid", "gid"] {
            let _ = Command::new("debugfs").args(["-w", "-R",
                &format!("set_inode_field /home/{} {field} 1000", c.username),
                root_img.to_str().unwrap()]).output();
        }
    }
    sparse_write(&mut f, &esp_img, lay.esp_lba);
    sparse_write(&mut f, &root_img, lay.root_lba);
    drop(f);
    println!("format: root ext4 LABEL=flarium packed from staging; ESP {esp_state}");
    println!("user: {} created in target passwd/shadow ({})", c.username,
             if c.password.is_empty() { "no password" } else { "password hashed" });
    println!("payloads queued: {}", c.payloads().join(", "));
    let _ = fs::remove_dir_all(&td);
    verify_file(target, Some(c))
}
fn verify_file(target: &Path, c: Option<&Choices>) -> i32 {
    let parts = read_gpt(target);
    println!("verify: GPT partitions {}", parts.iter()
        .map(|(n, a, b)| format!("{n} {}MiB", (b - a + 1) * SECTOR / 1048576))
        .collect::<Vec<_>>().join(", "));
    let root = parts.iter().find(|(n, _, _)| n == "flarium")
        .unwrap_or_else(|| die("verify: no flarium root partition"));
    if which("debugfs") {
        let td = std::env::temp_dir()
            .join(format!("flarium-verify-{}", std::process::id()));
        fs::create_dir_all(&td).unwrap();
        let img = td.join("root.img");
        {
            let mut src = fs::File::open(target).unwrap();
            src.seek(SeekFrom::Start(root.1 * SECTOR)).unwrap();
            let mut out = fs::File::create(&img).unwrap();
            let mut remaining = (root.2 - root.1 + 1) * SECTOR;
            let mut buf = vec![0u8; 1024 * 1024];
            while remaining > 0 {
                let n = src.read(&mut buf[..remaining.min(1048576) as usize]).unwrap();
                if n == 0 { break; }
                out.write_all(&buf[..n]).unwrap(); remaining -= n as u64;
            }
        }
        for path in ["/etc/flarium/setup.conf", "/etc/passwd",
                     "/var/lib/flarium/payload-queue.txt"] {
            let o = Command::new("debugfs")
                .args(["-R", &format!("cat {path}"), img.to_str().unwrap()])
                .output().unwrap();
            let body = String::from_utf8_lossy(&o.stdout).trim().to_string();
            println!("verify: {path}:\n  {}", body.replace('\n', "\n  "));
            if let Some(c) = c {
                if path.ends_with("passwd")
                    && !body.contains(&format!("{}:x:1000", c.username)) {
                    die("verify: user missing from target passwd");
                }
            }
        }
        let _ = fs::remove_dir_all(&td);
    }
    println!("verify: OK");
    0
}
fn parse_size(s: &str) -> u64 {
    let (num, unit) = s.split_at(s.len().saturating_sub(1));
    let n: f64 = num.parse().unwrap_or_else(|_| die(&format!("bad --size {s:?}")));
    let pow = match unit.to_ascii_uppercase().as_str() {
        "K" => 1, "M" => 2, "G" => 3, "T" => 4, _ => die("bad --size unit"),
    };
    (n * 1024f64.powi(pow)) as u64
}
fn check_block(dev: &str) -> u64 {
    if !Path::new(dev).exists() { die(&format!("{dev} does not exist")); }
    let base = Path::new(dev).file_name().unwrap().to_string_lossy().to_string();
    if let Ok(mounts) = fs::read_to_string("/proc/mounts") {
        for line in mounts.lines() {
            let src = line.split_whitespace().next().unwrap_or("");
            if src.starts_with("/dev/") && src != dev
                && src.trim_end_matches(|ch: char| ch.is_ascii_digit()
                                        || ch == 'p') == dev {
                die(&format!("{dev} has mounted filesystems ({src}); refusing"));
            }
            if src == dev {
                die(&format!("{dev} is mounted; refusing"));
            }
        }
    }
    let size = fs::read_to_string(format!("/sys/class/block/{base}/size"))
        .ok().and_then(|s| s.trim().parse::<u64>().ok())
        .map(|n| n * SECTOR).unwrap_or(0);
    if size > 0 && size < 4 * 1024 * 1024 * 1024 {
        die(&format!("{dev} is under 4 GiB; too small"));
    }
    size
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let cmd = args.get(1).map(|s| s.as_str()).unwrap_or("");
    let opt = |name: &str| args.windows(2)
        .find(|w| w[0] == name).map(|w| w[1].clone());
    let flag = |name: &str| args.iter().any(|a| a == name);
    let choices_path = opt("--choices");
    let c = Choices::load(choices_path.as_deref());
    let code = match cmd {
        "verify" => {
            let t = opt("--target-file")
                .unwrap_or_else(|| die("verify needs --target-file"));
            verify_file(Path::new(&t),
                        if choices_path.is_some() { Some(&c) } else { None })
        }
        "plan" | "install" => {
            if let Some(t) = opt("--target-file") {
                let size = parse_size(&opt("--size").unwrap_or_else(|| "8G".into()));
                if cmd == "plan" || flag("--dry-run") {
                    println!("{}", c.plan(&t, size));
                    println!("dry-run: nothing written"); 0
                } else {
                    let src = opt("--source").unwrap_or_else(|| "/".into());
                    install_file(&c, Path::new(&t), size, Path::new(&src))
                }
            } else if let Some(dev) = opt("--target") {
                let size = check_block(&dev);
                println!("{}", c.plan(&dev, size));
                if cmd == "plan" || flag("--dry-run") {
                    println!("dry-run: nothing written. Real install needs --confirm ERASE:{dev}");
                    0
                } else if opt("--confirm").as_deref() != Some(&format!("ERASE:{dev}")) {
                    die(&format!("refusing: pass --confirm ERASE:{dev} to erase {dev}"))
                } else {
                    die("block-device execution lands with the small-base image boot test; --target-file proves the engine today")
                }
            } else { die("give --target /dev/sdX or --target-file disk.img") }
        }
        _ => die("usage: flarium-install plan|install|verify [--choices F] [--target-file IMG|--target DEV]"),
    };
    exit(code);
}
