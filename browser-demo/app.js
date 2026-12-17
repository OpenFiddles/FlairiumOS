// FlairiumOS live browser demo.
//
// This module boots the real FlairiumOS console image (EmberKen kernel +
// FlairiumOS initramfs built by the GitHub Actions workflow) on a real x86_64
// QEMU compiled to WebAssembly (ktock/qemu-wasm). It is not a mock: the kernel
// and userspace run unmodified in QEMU's TCG emulation.
//
// The demo image is downloaded once, checked against the SHA-256 hashes in
// demo/demo.json, and kept in the browser's Cache Storage so a reboot does not
// download it again. The QEMU Wasm build has no live save-state API; the
// cached image is the reboot cache.

const $ = (id) => document.getElementById(id);
const statusEl = $('status');
const errorBox = $('error');
const errorTitle = $('error-title');
const errorMessage = $('error-message');
const imageInfoEl = $('image-info');
const cacheInfoEl = $('cache-info');
const screenEl = $('screen');

const CACHE_NAME = 'flairiumos-browser-demo-v1';
const QEMU_DIR = 'qemu/';
const DEMO_DIR = 'demo/';

let vmStarted = false;
let failed = false;
let booted = false;

function setStatus(text) {
  statusEl.textContent = text;
}

function showError(title, detail) {
  if (failed) return;
  failed = true;
  errorTitle.textContent = title;
  errorMessage.textContent =
    (detail ? detail + ' ' : '') +
    'The demo image stays cached in your browser, so a reboot downloads nothing again. ' +
    'Press Reboot QEMU to start a new VM.';
  errorBox.hidden = false;
  setStatus('Stopped: ' + title);
  try { errorBox.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (_) {}
}

function reboot() {
  // A full reload starts a fresh QEMU Wasm instance. The page load is the
  // safest restart for Emscripten pthreads, and the cached image makes it fast.
  window.location.reload();
}
for (const btn of document.querySelectorAll('[data-reboot]')) {
  btn.addEventListener('click', reboot);
}

// Watch every Web Worker that Emscripten/QEMU creates (pthread workers), so a
// crash in an emulator worker becomes a visible error with a Reboot button.
const NativeWorker = window.Worker;
if (NativeWorker) {
  window.Worker = function MonitoredWorker(url, options) {
    const worker = new NativeWorker(url, options);
    worker.addEventListener('error', (event) => {
      showError(
        'The emulator worker stopped',
        'A QEMU WebAssembly worker crashed' + (event.message ? ': ' + event.message : '.')
      );
    });
    worker.addEventListener('messageerror', () => {
      showError('The emulator worker stopped', 'A message to a QEMU WebAssembly worker could not be read.');
    });
    return worker;
  };
  window.Worker.prototype = NativeWorker.prototype;
}

window.addEventListener('error', (event) => {
  if (!vmStarted) return;
  if (!(event instanceof ErrorEvent)) return;
  const text = event.message || (event.error && String(event.error)) || 'unknown browser error';
  showError('The emulator hit a browser error', text + '.');
});

window.addEventListener('unhandledrejection', (event) => {
  if (!vmStarted) return;
  const reason = event.reason;
  const text = reason && (reason.message || String(reason));
  if (text) showError('The emulator stopped', text + '.');
});

// If the browser freezes or suspends the page while it is in the foreground
// (for example after the computer sleeps), timers stop. When they resume, a
// large gap means QEMU may have been paused; tell the visitor to reboot.
let lastBeat = performance.now();
setInterval(() => {
  const now = performance.now();
  const gap = now - lastBeat;
  lastBeat = now;
  if (vmStarted && !failed && !document.hidden && gap > 30000) {
    showError(
      'The emulator was asleep',
      'The browser paused this page for about ' + Math.round(gap / 1000) + ' seconds, so QEMU may have stopped running.'
    );
  }
}, 2000);

function formatBytes(n) {
  if (n >= 1000000) return (n / 1000000).toFixed(2) + ' MB';
  if (n >= 1000) return (n / 1000).toFixed(1) + ' kB';
  return n + ' bytes';
}

async function sha256Hex(buffer) {
  const digest = await crypto.subtle.digest('SHA-256', buffer);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('');
}

async function openCache() {
  try {
    if (!('caches' in window)) return null;
    return await caches.open(CACHE_NAME);
  } catch (err) {
    console.warn('Cache Storage unavailable:', err);
    return null;
  }
}

async function getDemoFile(cache, url, expectedBytes, expectedSha, label) {
  let buffer = null;
  let fromCache = false;

  if (cache) {
    try {
      const hit = await cache.match(url);
      if (hit) {
        const candidate = await hit.arrayBuffer();
        const sizeOk = candidate.byteLength === expectedBytes;
        const hashOk = !expectedSha || (await sha256Hex(candidate)) === expectedSha;
        if (sizeOk && hashOk) {
          buffer = candidate;
          fromCache = true;
        } else {
          await cache.delete(url);
        }
      }
    } catch (err) {
      console.warn('cache read failed for ' + url + ':', err);
    }
  }

  if (!buffer) {
    setStatus('Downloading ' + label + ' (' + formatBytes(expectedBytes) + ')...');
    const res = await fetch(url);
    if (!res.ok) throw new Error(label + ': HTTP ' + res.status + ' for ' + url);
    buffer = await res.arrayBuffer();
    if (buffer.byteLength !== expectedBytes) {
      throw new Error(label + ': got ' + buffer.byteLength + ' bytes, expected ' + expectedBytes);
    }
    if (expectedSha) {
      const actual = await sha256Hex(buffer);
      if (actual !== expectedSha) {
        throw new Error(label + ': SHA-256 mismatch (got ' + actual + ', expected ' + expectedSha + ')');
      }
    }
    if (cache) {
      try {
        await cache.put(
          url,
          new Response(buffer, { headers: { 'Content-Type': 'application/octet-stream' } })
        );
      } catch (err) {
        console.warn('cache write failed for ' + url + ':', err);
      }
    }
  }
  return { buffer, fromCache };
}

function loadScript(src) {
  return new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = src;
    script.onload = () => resolve();
    script.onerror = () => reject(new Error('Could not load ' + src));
    document.head.appendChild(script);
  });
}

async function main() {
  // QEMU Wasm uses pthreads and SharedArrayBuffer, which need a cross-origin
  // isolated page. GitHub Pages cannot send COOP/COEP headers, so
  // coi-serviceworker.js adds them through a service worker and reloads once.
  if (!window.crossOriginIsolated || typeof SharedArrayBuffer === 'undefined') {
    setStatus('Preparing the secure browser context (SharedArrayBuffer)...');
    setTimeout(() => {
      if (!window.crossOriginIsolated || typeof SharedArrayBuffer === 'undefined') {
        showError(
          'This browser cannot start QEMU',
          'QEMU needs cross-origin isolation (SharedArrayBuffer) and service workers. ' +
            'Use a current Chrome, Edge, Firefox or Safari over HTTPS and allow service workers for this site.'
        );
      }
    }, 10000);
    return;
  }

  // 1. Demo image metadata and files (cached in Cache Storage).
  setStatus('Loading demo image details...');
  const metaRes = await fetch(DEMO_DIR + 'demo.json', { cache: 'no-cache' });
  if (!metaRes.ok) throw new Error('demo/demo.json: HTTP ' + metaRes.status);
  const meta = await metaRes.json();
  const versionTag = encodeURIComponent(meta.version || 'dev');
  const kernelUrl = DEMO_DIR + meta.kernel_path + '?v=' + versionTag;
  const initrdUrl = DEMO_DIR + meta.initrd_path + '?v=' + versionTag;
  imageInfoEl.textContent =
    'Demo image: ' + meta.kernel_path + ' + ' + meta.initrd_path +
    ' (' + formatBytes(meta.total_bytes) + '). Kernel: EmberKen ' + meta.kernel_release + '.';

  const cache = await openCache();
  const kernel = await getDemoFile(cache, kernelUrl, meta.kernel_bytes, meta.kernel_sha256, 'kernel');
  const initrd = await getDemoFile(cache, initrdUrl, meta.initrd_bytes, meta.initrd_sha256, 'initramfs');
  const bothCached = kernel.fromCache && initrd.fromCache;
  cacheInfoEl.textContent = cache
    ? (bothCached
        ? 'Image cache: loaded from browser Cache Storage (' + formatBytes(meta.total_bytes) + '), no download needed.'
        : 'Image cache: downloaded and saved in browser Cache Storage (' + formatBytes(meta.total_bytes) + ').')
    : 'Image cache: Cache Storage is not available in this browser; the file was downloaded.';

  // 2. Terminal + PTY. The QEMU Wasm build talks to the guest serial console
  // through xterm-pty: terminal keyboard input goes to the pty, guest output
  // is written back to the terminal.
  const term = new Terminal({
    cursorBlink: true,
    fontSize: 14,
    fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
    scrollback: 3000,
    theme: {
      background: '#080604',
      foreground: '#f4ede4',
      cursor: '#f2762e',
      selectionBackground: '#5a3a24',
    },
  });
  term.open(screenEl);
  term.focus();

  const { master, slave } = openpty();
  term.loadAddon(master);

  term.onWriteParsed(() => {
    // Always keep the live console scrolled to the newest output.
    term.scrollToBottom();
    const buf = term.buffer.active;
    for (let i = 0; i < buf.length; i++) {
      const line = buf.getLine(i);
      const text = line ? line.translateToString(true) : '';
      if (!text) continue;
      // The guest stopping on its own (poweroff/halt/panic) may leave the
      // Emscripten runtime alive without calling Module.onExit, so watch the
      // console for the kernel's own stop lines too.
      if (
        text.includes('reboot: Power down') ||
        text.includes('Kernel panic - not syncing') ||
        text.includes('---[ end Kernel panic')
      ) {
        showError(
          'The VM stopped',
          'The guest powered off or panicked in the VM (for example after `flarium poweroff`).'
        );
        return;
      }
      if (!booted && (text.includes('The fire is lit') || text.includes('flarium:/#'))) {
        booted = true;
        setStatus('FlairiumOS is running. Click the screen and type `flarium help`.');
      }
    }
  });

  $('focus-screen').addEventListener('click', () => term.focus());
  screenEl.parentElement.addEventListener('mousedown', () => setTimeout(() => term.focus(), 0));
  $('send-help').addEventListener('click', () => {
    term.focus();
    master.writeFrom('flarium help\n');
  });

  // 3. Tell the QEMU Wasm loader where its files are and which guest to boot.
  // The kernel and initramfs are written into Emscripten's in-memory FS before
  // QEMU starts; QEMU does a direct kernel boot (no disk image).
  const urls = (p) => new URL(QEMU_DIR + p, document.baseURI).href;
  window.Module = {
    arguments: [
      '-nographic',
      '-M', 'pc',
      '-m', '512M',
      '-accel', 'tcg,tb-size=500',
      '-L', '/pack-rom/',
      '-nic', 'none',
      '-kernel', '/demo/vmlinuz-ember',
      '-initrd', '/demo/initrd.gz',
      '-append', 'console=ttyS0',
    ],
    locateFile: (path) => urls(path),
    mainScriptUrlOrBlob: urls('out.js'),
    preRun: [
      (mod) => {
        mod.FS.mkdir('/demo');
        mod.FS.writeFile('/demo/vmlinuz-ember', new Uint8Array(kernel.buffer));
        mod.FS.writeFile('/demo/initrd.gz', new Uint8Array(initrd.buffer));
      },
    ],
    print: (text) => console.log('[qemu] ' + text),
    printErr: (text) => console.error('[qemu] ' + text),
    onAbort: (what) => showError('QEMU stopped', 'The emulator aborted: ' + what + '.'),
    onExit: (code) =>
      showError('The VM stopped', 'QEMU exited with code ' + code + ' (this happens after `flarium poweroff`).'),
    pty: slave,
  };

  setStatus('Loading QEMU Wasm...');
  await loadScript(QEMU_DIR + 'load-rom.js');
  const { default: initEmscriptenModule } = await import(/* @vite-ignore */ urls('out.js'));

  setStatus('Starting QEMU (x86_64, TCG)...');
  vmStarted = true;
  await initEmscriptenModule(window.Module);
  if (!failed) {
    setStatus('QEMU is running. The FlairiumOS console usually appears in a few seconds...');
  }

  // Same PTY poll shim as the QEMU Wasm x86_64 demo page: keep the pty readable
  // state visible to Emscripten's TTY so the guest console gets input and output.
  const oldPoll = window.Module.TTY.stream_ops.poll;
  const pty = window.Module.pty;
  window.Module.TTY.stream_ops.poll = function (stream, timeout) {
    if (!pty.readable) {
      return (pty.readable ? 1 : 0) | (pty.writable ? 4 : 0);
    }
    return oldPoll.call(stream, timeout);
  };
}

main().catch((err) => {
  console.error('FlairiumOS demo failed:', err);
  showError('QEMU could not start', err && err.message ? err.message : String(err));
});
