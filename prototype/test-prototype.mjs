// Minimal-DOM test harness for setup-screen.html (no dependencies).
// Run: node test-prototype.mjs   (exit 0 = all checks passed)
import { readFileSync } from "node:fs";
import vm from "node:vm";

const html = readFileSync(new URL("./setup-screen.html", import.meta.url), "utf8");
const scriptSrc = html.match(/<script>([\s\S]*)<\/script>/)[1];

/* ---------- tiny DOM ---------- */
const VOID = new Set(["input", "meta", "link", "br", "hr", "img"]);
const decode = s => s.replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">")
                     .replace(/&quot;/g, '"').replace(/&nbsp;/g, " ");
class El {
  constructor(tag) {
    this.tagName = tag.toUpperCase(); this.attrs = {}; this.childNodes = [];
    this.parent = null; this.listeners = {}; this.dataset = {}; this._checked = false;
    this._value = undefined; this.disabled = false;
    const self = this;
    this.classList = {
      _set: new Set(),
      add(...c) { c.forEach(x => this._set.add(x)); },
      remove(...c) { c.forEach(x => this._set.delete(x)); },
      contains(c) { return this._set.has(c); },
      toggle(c, force) { const on = force === undefined ? !this._set.has(c) : !!force;
        on ? this._set.add(c) : this._set.delete(c); return on; }
    };
    this.style = { _vars: {}, setProperty(k, v) { this._vars[k] = v; } };
    Object.defineProperty(this, "className", {
      get() { return [...self.classList._set].join(" "); },
      set(v) { self.classList._set = new Set(String(v).split(/\s+/).filter(Boolean)); }
    });
    Object.defineProperty(this, "children", { get() { return self.childNodes.filter(n => n instanceof El); } });
    Object.defineProperty(this, "checked", {
      get() { return self._checked; }, set(v) { self._checked = !!v; }
    });
    Object.defineProperty(this, "type", {
      get() { return self.attrs.type || (self.tagName === "BUTTON" ? "submit" : "text"); },
      set(v) { self.attrs.type = v; }
    });
    Object.defineProperty(this, "value", {
      get() {
        if (self.tagName === "SELECT") {
          const opts = self.children.filter(c => c.tagName === "OPTION");
          const sel = opts.find(o => o._selected) || opts[0];
          return sel ? (sel.attrs.value !== undefined ? sel.attrs.value : sel.textContent.trim()) : "";
        }
        return self._value !== undefined ? self._value : (self.attrs.value || "");
      },
      set(v) {
        if (self.tagName === "SELECT") {
          self.children.filter(c => c.tagName === "OPTION").forEach(o =>
            o._selected = (o.attrs.value !== undefined ? o.attrs.value : o.textContent.trim()) === String(v));
        } else self._value = String(v);
      }
    });
    Object.defineProperty(this, "textContent", {
      get() { return self.childNodes.map(n => n instanceof El ? n.textContent : n.text).join(""); },
      set(v) { self.childNodes = v === "" ? [] : [{ text: String(v) }]; }
    });
    Object.defineProperty(this, "innerHTML", {
      get() { return ""; },
      set(v) { self.childNodes = []; parseInto(String(v), self); }
    });
  }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "class") this.className = v; }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  appendChild(c) { c.parent = this; this.childNodes.push(c); return c; }
  addEventListener(t, fn) { (this.listeners[t] ||= []).push(fn); }
  focus() {}
  dispatch(type, props = {}) {
    const ev = { target: this, preventDefault() {}, ...props };
    let node = this;
    while (node) { (node.listeners[type] || []).forEach(fn => fn(ev)); node = node.parent; }
  }
  click() {
    if (this.disabled) return;
    if (this.tagName === "INPUT" && this.type === "checkbox") { this.checked = !this.checked; this.dispatch("click"); this.dispatch("change"); return; }
    if (this.tagName === "INPUT" && this.type === "radio") {
      root.querySelectorAll(`input[name="${this.attrs.name}"]`).forEach(r => r.checked = r === this);
      this.dispatch("click"); this.dispatch("change"); return;
    }
    this.dispatch("click");
  }
  querySelectorAll(sel) { const out = []; walk(this, e => { if (e !== this && matches(e, sel)) out.push(e); }); return out; }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
function walk(el, fn) { fn(el); el.children.forEach(c => walk(c, fn)); }
function matches(el, sel) {
  return sel.split(",").some(part => {
    part = part.trim();
    const tag = part.match(/^[a-zA-Z][\w-]*/);
    if (tag && el.tagName !== tag[0].toUpperCase()) return false;
    for (const m of part.matchAll(/\.([\w-]+)/g)) if (!el.classList.contains(m[1])) return false;
    const id = part.match(/#([\w-]+)/); if (id && el.attrs.id !== id[1]) return false;
    for (const m of part.matchAll(/\[([\w-]+)(?:="([^"]*)")?\]/g)) {
      if (!(m[1] in el.attrs)) return false;
      if (m[2] !== undefined && el.attrs[m[1]] !== m[2]) return false;
    }
    if (part.includes(":checked") && !el.checked) return false;
    return true;
  });
}
function parseAttrs(el, s) {
  for (const m of s.matchAll(/([\w-]+)(?:="([^"]*)")?/g)) {
    const [, k, v] = m; el.attrs[k] = v === undefined ? "" : decode(v);
    if (k === "class") el.className = el.attrs[k];
    if (k === "checked") el._checked = true;
    if (k === "selected") el._selected = true;
    if (k.startsWith("data-")) el.dataset[k.slice(5).replace(/-(\w)/g, (_, c) => c.toUpperCase())] = el.attrs[k];
  }
}
function parseInto(src, container) {
  const stack = [container];
  const tokens = src.match(/<!--[\s\S]*?-->|<!doctype[^>]*>|<\/?[a-zA-Z][^>]*>|[^<]+/gi) || [];
  for (const tok of tokens) {
    if (tok.startsWith("<!--") || /^<!doctype/i.test(tok)) continue;
    if (tok.startsWith("</")) {
      const name = tok.slice(2, -1).trim().toUpperCase();
      for (let i = stack.length - 1; i > 0; i--) if (stack[i].tagName === name) { stack.length = i; break; }
      continue;
    }
    if (tok.startsWith("<")) {
      const m = tok.match(/^<([a-zA-Z][\w-]*)([\s\S]*?)\/?>$/);
      const el = new El(m[1]); parseAttrs(el, m[2]);
      stack[stack.length - 1].appendChild(el);
      if (!VOID.has(m[1].toLowerCase()) && !tok.endsWith("/>")) stack.push(el);
      continue;
    }
    stack[stack.length - 1].childNodes.push({ text: decode(tok) });
  }
}
const root = new El("html");
parseInto(html.replace(/<script>[\s\S]*<\/script>/, "").replace(/<style>[\s\S]*<\/style>/, ""), root);
const document = {
  documentElement: root,
  createElement: t => new El(t),
  querySelectorAll: s => root.querySelectorAll(s),
  querySelector: s => root.querySelector(s),
  getElementById: id => { let found = null; walk(root, e => { if (!found && e.attrs.id === id) found = e; }); return found; }
};
const sandbox = { document, window: { scrollTo() {} }, location: { reload() {} },
  console, setInterval, clearInterval, setTimeout, clearTimeout, Intl };
vm.createContext(sandbox);
vm.runInContext(scriptSrc, sandbox);

/* ---------- checks ---------- */
let pass = 0, fail = 0;
const ok = (name, cond, extra = "") => { cond ? pass++ : fail++;
  console.log((cond ? "PASS " : "FAIL ") + name + (extra ? " — " + extra : "")); };
const $ = id => document.getElementById(id);
const visible = () => document.querySelectorAll(".screen").find(s => s.classList.contains("on"))?.dataset.id;
const next = () => $("nextBtn").click();
const back = () => $("backBtn").click();
const err = () => $("err").textContent;
const radio = (name, value) => document.querySelectorAll(`input[name="${name}"]`)
  .find(r => r.attrs.value === value).click();
const sleep = ms => new Promise(r => setTimeout(r, ms));

// static checks
const jsIds = [...new Set([...scriptSrc.matchAll(/\$\("([\w-]+)"\)/g)].map(m => m[1]))];
const htmlIds = new Set([...html.matchAll(/ id="([\w-]+)"/g)].map(m => m[1]));
ok("every $(\"id\") in JS exists in HTML (or is created dynamically)",
   jsIds.every(id => htmlIds.has(id) || id === "restartProto"),
   jsIds.filter(id => !htmlIds.has(id)).join(","));
ok("no external resources", !/(src|href)\s*=\s*"https?:/i.test(html));
ok("no emoji in markup", !/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}]/u.test(html.replace(/<script>[\s\S]*<\/script>/, "")));
ok("20 screens present", document.querySelectorAll(".screen").length === 20);
const staticButtons = document.querySelectorAll("button");
const covered = b => b.attrs.id || b.classList.contains("switch") || b.attrs["data-a11y"] ||
  b.classList.contains("wifi") || b.classList.contains("swatch");
ok("every button (static + JS-created) has an id, switch/wifi/swatch class, or a11y hook",
   staticButtons.every(covered), staticButtons.filter(b => !covered(b)).length + " uncovered");

// installer flow
ok("starts on try/install choice", visible() === "try");
radio("mode", "try"); next();
ok("Try path shows live-session screen", visible() === "try-live");
back(); ok("Back returns to choice", visible() === "try");
radio("mode", "install"); next();
ok("Install path goes to language/keyboard", visible() === "locale");
next(); ok("network screen", visible() === "network");
document.querySelectorAll(".wifi")[0].click(); // HomeWiFi (secured)
next(); ok("secured Wi-Fi without password is blocked", visible() === "network" && /password/i.test(err()), err());
$("wifiPass").value = "correct-horse"; next();
ok("disk screen after Wi-Fi password", visible() === "disk");
radio("disk", "mmcblk0"); next();
radio("partmode", "alongside"); next();
ok("alongside on empty disk is blocked with guidance",
   visible() === "partition" && /nothing to install alongside/.test(err()), err());
back(); radio("disk", "sda"); next();
ok("partition screen for chosen disk", visible() === "partition" && /Ubuntu/.test($("partitionSub").textContent));
radio("partmode", "alongside");
$("alongSlider").value = "100"; $("alongSlider").dispatch("input");
ok("alongside slider + bar update", /100 GB for FlairiumOS/.test($("alongLabel").textContent) &&
   $("barNew").style.width.startsWith("39"), $("alongLabel").textContent + " / " + $("barNew").style.width);
radio("partmode", "manual");
const uses = document.querySelectorAll(".manualUse");
uses[0].value = "root"; // EFI as root too -> two roots
next(); ok("manual layout with two roots is blocked", visible() === "partition" && /exactly one root/.test(err()), err());
uses[0].value = "root"; uses[2].value = "keep"; // EFI as the only root
next(); ok("EFI partition as root is blocked", visible() === "partition" && /EFI/.test(err()), err());
uses[0].value = "keep"; uses[2].value = "root";
radio("partmode", "alongside"); next();
ok("encryption screen", visible() === "encrypt");
$("encSwitch").click();
next(); ok("encryption on without passphrase is blocked", visible() === "encrypt" && /passphrase/i.test(err()), err());
$("encPass").value = "ember-ember-1"; $("encPass2").value = "different-1"; next();
ok("mismatched passphrases blocked", visible() === "encrypt" && /do not match/.test(err()), err());
$("encPass2").value = "ember-ember-1"; next();
ok("hostname screen", visible() === "hostname");
$("hostname").value = "-bad name!"; next();
ok("invalid hostname blocked", visible() === "hostname" && /Computer names/.test(err()), err());
$("hostname").value = "alyshia-ember"; $("hostname").dispatch("input");
ok("hostname preview updates", $("hostnamePreview").textContent === "alyshia-ember.local");
next(); ok("summary screen", visible() === "summary");
const summary = $("summaryList").textContent;
ok("summary reflects choices (disk/alongside/LUKS/UEFI/hostname)",
   /SATA SSD/.test(summary) && /100 GB/.test(summary) && /LUKS/.test(summary) &&
   /UEFI boot entry/.test(summary) && /alyshia-ember/.test(summary));
next(); ok("install blocked until confirmation ticked", visible() === "summary" && /confirmation/.test(err()), err());
back(); back(); back(); // summary -> hostname -> encrypt -> partition
radio("partmode", "guided"); next(); next(); next();
ok("guided-erase summary says exactly what is erased",
   visible() === "summary" && /Erase \/dev\/sda entirely/.test($("summaryList").textContent) &&
   /Everything on the SATA SSD/.test($("eraseWarn").textContent) &&
   /everything on this disk will be erased/.test($("confirmLabel").textContent));
back(); back(); back();
radio("partmode", "alongside"); next(); next(); next();
ok("back to alongside summary for the install run", visible() === "summary" && /Shrink Ubuntu/.test($("summaryList").textContent));
$("confirmErase").click(); next();
ok("installing screen with stages", visible() === "installing" && $("installSteps").children.length === 5);
for (let i = 0; i < 120 && visible() !== "reboot"; i++) await sleep(100);
ok("install progress completes to reboot screen", visible() === "reboot" && $("installPct").textContent === "100",
   "pct=" + $("installPct").textContent);
next(); await sleep(1000);
ok("restart lands on first-boot welcome", visible() === "fb-welcome");
next(); ok("timezone screen", visible() === "timezone");
$("skipBtn").click(); ok("skip bypasses timezone to account", visible() === "account");
$("fullname").value = "Alyshia Air"; $("fullname").dispatch("input");
ok("username auto-suggested from name", $("username").value === "alyshia-air", $("username").value);
$("username").value = "Bad Name"; $("password").value = "hunter2x"; $("password2").value = "hunter2x"; next();
ok("invalid username blocked", visible() === "account" && /Username/.test(err()), err());
$("username").value = "alyshia"; $("password2").value = "nope-nope"; next();
ok("mismatched passwords blocked", visible() === "account" && /do not match/.test(err()), err());
$("password2").value = "hunter2x"; next();
ok("profile screen", visible() === "profile");
radio("profile", "Light"); next();
ok("preferences screen", visible() === "prefs");
document.querySelectorAll(".swatch")[2].click(); // Sky
ok("accent swatch applies CSS vars live",
   root.style._vars["--ember"] === "#2c8ae8" && /Sky accent/.test($("accentNote").textContent));
next(); ok("privacy screen", visible() === "privacy");
$("statsSwitch").click();
ok("privacy switch toggles", $("statsSwitch").getAttribute("aria-checked") === "true");
next(); ok("apps screen with aircake total", visible() === "apps" && /aircake/.test($("appTotal").textContent),
   $("appTotal").textContent);
const before = $("appTotal").textContent;
document.querySelectorAll(".appBox").find(b => b.attrs.value === "VLC").click();
ok("app checkbox updates total", $("appTotal").textContent !== before, $("appTotal").textContent);
next(); ok("tour screen", visible() === "tour");
next(); ok("finish screen", visible() === "finish");
const finish = $("finishList").textContent;
ok("finish reflects profile/accent/account/privacy/apps",
   /Light profile/.test(finish) && /Sky accent/.test(finish) && /alyshia/.test(finish) &&
   /Stats on/.test(finish) && /VLC/.test(finish));
ok("finish title uses first name", /Alyshia/.test($("finishTitle").textContent), $("finishTitle").textContent);
ok("progress bar reached 100%", $("progressbar").getAttribute("aria-valuenow") === "100");
next();
ok("final welcome + restart button", /Welcome to Ember/.test($("card").textContent) && !!$("restartProto"));

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
