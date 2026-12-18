#!/usr/bin/env bash
# Build the Alpine-free AirBase boot stage: EmberKen + AirLibc + Rust airbase.
#
# Produces a root filesystem from scratch (no Alpine minirootfs, no apk, no
# BusyBox, no musl) and packs it as an initramfs for a real QEMU boot:
#
#   base/airbase/airbase-rootfs/           staged root tree
#   dist/flarium-airbase-initramfs.cpio.gz
#   dist/vmlinuz-ember                     (EmberKen, fetched pinned)
#
# Contents:
#   /sbin/airinit, /bin/airsh     Rust no_std PID 1 + shell (airbase/)
#   /usr/bin/airhello             C program compiled against AirLibc
#   /usr/lib/airlibc/             AirLibc static library + crt1.o
#   /usr/include/                 AirLibc headers
#   /etc/os-release, motd, ...    our own base config, no Alpine branding
#
# Environment:
#   AIRLIBC_DIR       path to a local AirLibc checkout (default: cache/airlibc;
#                     cloned from GitHub at AIRLIBC_COMMIT if missing)
#   AIRLIBC_COMMIT    AirLibc commit to fetch (default below)
#   EMBERKEN_KERNEL   use this vmlinuz instead of fetching the pinned release
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"

AIRLIBC_REPO="https://github.com/OpenFiddles/AirLibc.git"
AIRLIBC_COMMIT="${AIRLIBC_COMMIT:-f1d3564a65cfef438548a5055b415629934d94f6}"
AIRLIBC_DIR="${AIRLIBC_DIR:-$ROOT/cache/airlibc}"
OUT="$ROOT/base/airbase"
INITRD="$ROOT/dist/flarium-airbase-initramfs.cpio.gz"
R="$OUT/airbase-rootfs"

export PATH="$HOME/.cargo/bin:$PATH"
if ! command -v cargo >/dev/null 2>&1; then
    echo "build-airbase: FATAL: cargo not found" >&2
    exit 1
fi

step() { printf '\n== %s ==\n' "$*"; }

step "AirLibc (Rust libc replacement)"
if [ ! -f "$AIRLIBC_DIR/Cargo.toml" ]; then
    mkdir -p "$(dirname "$AIRLIBC_DIR")"
    git clone --quiet "$AIRLIBC_REPO" "$AIRLIBC_DIR"
fi
git -C "$AIRLIBC_DIR" fetch --quiet origin "$AIRLIBC_COMMIT" 2>/dev/null || true
git -C "$AIRLIBC_DIR" checkout --quiet "$AIRLIBC_COMMIT" 2>/dev/null || true
(cd "$AIRLIBC_DIR" && cargo run --quiet --release --bin airlibc-build)
ls -la "$AIRLIBC_DIR/out/libairlibc.a" "$AIRLIBC_DIR/out/crt1.o"
ls -la "$AIRLIBC_DIR/out/libairlibc.so" "$AIRLIBC_DIR/out/crt1_dyn.o" "$AIRLIBC_DIR/out/ld-airlibc.so"

step "AirBase Rust no_std init + shell (no libc, no C)"
RUSTFLAGS="-C link-arg=-nostdlib -C link-arg=-static -C link-arg=-no-pie" \
    cargo build --manifest-path airbase/Cargo.toml --release --quiet
file airbase/target/release/airinit airbase/target/release/airsh

step "airhello: C program linked against AirLibc"
mkdir -p "$OUT/airbase-gen"
cat > "$OUT/airbase-gen/airhello.c" <<'CEOF'
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/utsname.h>

int main(void) {
    char *hello = malloc(64);
    if (!hello) return 1;
    snprintf(hello, 64, "hello from AirLibc (pid %d)", (int)getpid());
    struct utsname u;
    if (uname(&u) == 0)
        printf("airhello: %s on %s %s (%s)\n", hello, u.sysname, u.release, u.machine);
    else
        printf("airhello: %s\n", hello);
    int n = 0;
    for (int i = 1; i <= 10; i++) n += i * i;
    printf("airhello: sum of squares 1..10 = %d, strlen=%d, malloc-free ok\n",
           n, (int)strlen(hello));
    free(hello);
    return 0;
}
CEOF
gcc -nostdlib -static -no-pie -fno-stack-protector -fno-builtin -O2 \
    -I "$AIRLIBC_DIR/out/include" \
    "$OUT/airbase-gen/airhello.c" \
    "$AIRLIBC_DIR/out/crt1.o" "$AIRLIBC_DIR/out/libairlibc.a" \
    "$(gcc -print-libgcc-file-name)" \
    -o "$OUT/airbase-gen/airhello"
file "$OUT/airbase-gen/airhello"

step "dynamic AirLibc: libairsample.so, airhello_dyn (C), airrust_dyn (Rust)"
mkdir -p "$OUT/airbase-gen"
cat > "$OUT/airbase-gen/airsample.map" <<'MEOF'
V1 { global: versioned; sample_add; sample_greet; sample_ifunc; local: *; };
V2 { global: versioned; } V1;
MEOF
cat > "$OUT/airbase-gen/airsample.c" <<'CEOF'
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
__thread int sample_tls = 40;
__attribute__((constructor)) static void sample_ctor(void) {
    printf("airsample: ctor ran tls=%d\n", sample_tls);
    sample_tls += 2;
}
__attribute__((destructor)) static void sample_dtor(void) {
    printf("airsample: dtor ran\n");
}
int sample_add(int a, int b) { return a + b; }
char *sample_greet(const char *who) {
    char *p = malloc(160);
    snprintf(p, 160, "hello %s from shared lib, tls=%d", who, sample_tls);
    return p;
}
static int sample_ifunc_impl(void) { return 777; }
static void *sample_ifunc_resolve(void) { return (void *)sample_ifunc_impl; }
int sample_ifunc(void) __attribute__((ifunc("sample_ifunc_resolve")));
int versioned_v1(void) { return 1; }
int versioned_v2(void) { return 2; }
__asm__(".symver versioned_v1,versioned@V1");
__asm__(".symver versioned_v2,versioned@@V2");
CEOF
gcc -shared -fPIC -nostdlib -fno-stack-protector -fno-builtin -O2 \
    -I "$AIRLIBC_DIR/out/include" \
    "$OUT/airbase-gen/airsample.c" \
    -Wl,--version-script="$OUT/airbase-gen/airsample.map" \
    -Wl,-soname,libairsample.so \
    -o "$OUT/airbase-gen/libairsample.so"
file "$OUT/airbase-gen/libairsample.so"

cat > "$OUT/airbase-gen/airhello_dyn.c" <<'CEOF'
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <dlfcn.h>
__thread int main_tls = 10;
int sample_add(int, int);
char *sample_greet(const char *);
int sample_ifunc(void);
int versioned(void);
extern int versioned_v1(void);
__asm__(".symver versioned_v1,versioned@V1");
int main(void) {
    main_tls += 5;
    char *p = malloc(64);
    if (!p) return 1;
    snprintf(p, 64, "malloc ok strlen=%d", (int)strlen("airlibc"));
    printf("airhello_dyn: dynamic C program ran on AirLibc (pid %d, tls=%d, %s)\n",
           (int)getpid(), main_tls, p);
    free(p);
    printf("airhello_dyn: shared add=%d ifunc=%d\n", sample_add(20, 22), sample_ifunc());
    printf("airhello_dyn: versions default=%d v1=%d\n", versioned(), versioned_v1());
    char *g = sample_greet("flairium");
    printf("airhello_dyn: %s\n", g);
    free(g);
    void *h = dlopen("/usr/lib/airlibc/libairsample.so", RTLD_NOW | RTLD_GLOBAL);
    if (!h) {
        printf("airhello_dyn: dlopen failed: %s\n", dlerror());
        return 1;
    }
    int (*add)(int, int) = (int (*)(int, int))dlsym(h, "sample_add");
    printf("airhello_dyn: dlopen/dlsym add=%d\n", add ? add(3, 4) : -1);
    printf("airhello_dyn: dlclose=%d\n", dlclose(h));
    return 0;
}
CEOF
"$AIRLIBC_DIR/target/release/airlibc-gcc" --dynamic -O2 \
    -I "$AIRLIBC_DIR/out/include" \
    "$OUT/airbase-gen/airhello_dyn.c" \
    -L "$OUT/airbase-gen" -lairsample \
    -o "$OUT/airbase-gen/airhello_dyn"
file "$OUT/airbase-gen/airhello_dyn"

cat > "$OUT/airbase-gen/airrust_dyn.rs" <<'REOF'
use std::ffi::CString;
extern "C" {
    fn dlopen(path: *const u8, flags: i32) -> *mut u8;
    fn dlsym(handle: *mut u8, symbol: *const u8) -> *mut u8;
    fn dlclose(handle: *mut u8) -> i32;
}
fn main() {
    let v: Vec<i32> = (1..=10).collect();
    let sum: i32 = v.iter().sum();
    println!("airrust_dyn: Rust std program ran on AirLibc (sum={}, len={})", sum, v.len());
    let path = CString::new("/usr/lib/airlibc/libairsample.so").unwrap();
    let sym = CString::new("sample_add").unwrap();
    unsafe {
        let h = dlopen(path.as_ptr() as *const u8, 0x2 | 0x100);
        if h.is_null() {
            println!("airrust_dyn: dlopen failed");
            return;
        }
        let p = dlsym(h, sym.as_ptr() as *const u8);
        if !p.is_null() {
            let add: extern "C" fn(i32, i32) -> i32 = std::mem::transmute(p);
            println!("airrust_dyn: shared lib add={}", add(20, 22));
        }
        dlclose(h);
    }
}
REOF
"$AIRLIBC_DIR/target/release/airlibc-rustc" --edition=2021 -O -C panic=abort \
    "$OUT/airbase-gen/airrust_dyn.rs" \
    -o "$OUT/airbase-gen/airrust_dyn"
file "$OUT/airbase-gen/airrust_dyn"

step "upstream cJSON dynamic shared library + airjson_dyn"
if [ ! -s "$OUT/airbase-gen/cJSON.c" ]; then
    curl -fsSL --retry 3 -o "$OUT/airbase-gen/cJSON.c" \
        https://raw.githubusercontent.com/DaveGamble/cJSON/v1.7.18/cJSON.c
    curl -fsSL --retry 3 -o "$OUT/airbase-gen/cJSON.h" \
        https://raw.githubusercontent.com/DaveGamble/cJSON/v1.7.18/cJSON.h
fi
gcc -shared -fPIC -nostdlib -fno-stack-protector -fno-builtin -O2 \
    -I "$AIRLIBC_DIR/out/include" -I "$OUT/airbase-gen" \
    "$OUT/airbase-gen/cJSON.c" -Wl,-soname,libcjson.so \
    -o "$OUT/airbase-gen/libcjson.so"
cat > "$OUT/airbase-gen/airjson_dyn.c" <<'CEOF'
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "cJSON.h"
int main(void) {
    const char *text = "{\"name\":\"FlairiumOS\",\"version\":2,\"libs\":[\"airlibc\",\"airp\"]}";
    cJSON *root = cJSON_Parse(text);
    if (!root) { printf("airjson_dyn: parse failed\n"); return 1; }
    cJSON *name = cJSON_GetObjectItemCaseSensitive(root, "name");
    cJSON *ver = cJSON_GetObjectItemCaseSensitive(root, "version");
    char *out = cJSON_PrintUnformatted(root);
    cJSON *round = cJSON_Parse(out);
    printf("airjson_dyn: upstream cJSON shared lib ok name=%s version=%d roundtrip=%d\n",
           (name && name->valuestring) ? name->valuestring : "?", ver ? ver->valueint : -1,
           cJSON_Compare(root, round, 1));
    free(out);
    cJSON_Delete(round);
    cJSON_Delete(root);
    return 0;
}
CEOF
"$AIRLIBC_DIR/target/release/airlibc-gcc" --dynamic -O2 \
    -I "$AIRLIBC_DIR/out/include" -I "$OUT/airbase-gen" \
    "$OUT/airbase-gen/airjson_dyn.c" \
    -L "$OUT/airbase-gen" -lcjson \
    -o "$OUT/airbase-gen/airjson_dyn"
file "$OUT/airbase-gen/airjson_dyn"

step "root filesystem from scratch"
rm -rf "$R"
mkdir -p "$R"/{bin,sbin,etc,proc,sys,dev,tmp,run,root,lib,var,usr/bin,usr/sbin,usr/lib/airlibc,usr/include}
install -m 0755 airbase/target/release/airinit "$R/sbin/airinit"
install -m 0755 airbase/target/release/airsh "$R/bin/airsh"
install -m 0755 "$OUT/airbase-gen/airhello" "$R/usr/bin/airhello"
install -m 0755 "$OUT/airbase-gen/airhello_dyn" "$R/usr/bin/airhello_dyn"
install -m 0755 "$OUT/airbase-gen/airrust_dyn" "$R/usr/bin/airrust_dyn"
install -m 0755 "$OUT/airbase-gen/airjson_dyn" "$R/usr/bin/airjson_dyn"
install -m 0755 "$AIRLIBC_DIR/out/ld-airlibc.so" "$R/lib/ld-airlibc.so"
install -m 0755 "$OUT/airbase-gen/libcjson.so" "$R/usr/lib/airlibc/libcjson.so"
install -m 0755 "$AIRLIBC_DIR/out/libairlibc.so" "$R/usr/lib/airlibc/libairlibc.so"
install -m 0755 "$OUT/airbase-gen/libairsample.so" "$R/usr/lib/airlibc/libairsample.so"
install -m 0644 "$AIRLIBC_DIR/out/libairlibc.a" "$R/usr/lib/airlibc/libairlibc.a"
install -m 0644 "$AIRLIBC_DIR/out/crt1.o" "$R/usr/lib/airlibc/crt1.o"
install -m 0644 "$AIRLIBC_DIR/out/crt1_dyn.o" "$R/usr/lib/airlibc/crt1_dyn.o"
cp -R "$AIRLIBC_DIR/out/include/." "$R/usr/include/"
ln -sfn /sbin/airinit "$R/init"
ln -sfn /bin/airsh "$R/bin/sh"

cat > "$R/etc/os-release" <<'EOF'
NAME="FlairiumOS"
ID=flairium
ID_LIKE=flairium
PRETTY_NAME="FlairiumOS AirBase"
VERSION_ID="0.1-airbase"
HOME_URL="https://github.com/OpenFiddles/FlairiumOS"
EOF
cat > "$R/etc/motd" <<'EOF'
FlairiumOS AirBase: EmberKen kernel, AirLibc runtime, Rust no_std init/shell.
Built from scratch. Try: help, uname, ls /, cat /etc/os-release, airhello, airhello_dyn, airrust_dyn, airjson_dyn.
EOF
echo "flairium" > "$R/etc/hostname"
cat > "$R/etc/passwd" <<'EOF'
root:x:0:0:root:/root:/bin/airsh
EOF
cat > "$R/etc/group" <<'EOF'
root:x:0:
EOF

echo "  staged files:"
(cd "$R" && find . -type f -o -type l | sort | sed 's/^/    /' | head -20)
echo "    ... total entries: $(cd "$R" && find . | wc -l)"
echo "  Alpine traces in rootfs tree: $(grep -rIl -i 'alpine\|/lib/apk\|apk-tools' "$R" 2>/dev/null | wc -l) files"

step "initramfs cpio.gz (newc)"
mkdir -p "$ROOT/dist"
python3 scripts/make-airbase-cpio.py "$R" "$INITRD"
ls -la "$INITRD"

step "EmberKen kernel"
if [ -n "${EMBERKEN_KERNEL:-}" ]; then
    install -m 0644 "$EMBERKEN_KERNEL" "$ROOT/dist/vmlinuz-ember"
elif [ ! -s "$ROOT/dist/vmlinuz-ember" ]; then
    scripts/fetch-emberken.sh --out "$OUT/emberken-rel"
    cp "$(find "$OUT/emberken-rel" -name 'vmlinuz-*' | head -1)" "$ROOT/dist/vmlinuz-ember"
fi
ls -la "$ROOT/dist/vmlinuz-ember"
echo
echo "AirBase boot stage ready:"
echo "  kernel:    $ROOT/dist/vmlinuz-ember"
echo "  initramfs: $INITRD"
