const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const rootDir = path.join(__dirname, "..");
const htmlPath = path.join(rootDir, "app", "src", "main", "assets", "ftmk_map.html");
const html = fs.readFileSync(htmlPath, "utf8");

// Extract the QR share helper script block
const match = html.match(/<script\s+id="qr-share-controller">([\s\S]*?)<\/script>/);
if (!match) {
  console.error('FAIL: <script id="qr-share-controller"> not found in ftmk_map.html');
  process.exit(1);
}

const scriptCode = match[1];

const elements = {};
function makeEl(id) {
  return {
    id,
    style: {},
    textContent: "",
    classList: {
      classes: new Set(["hidden"]),
      add(c) { this.classes.add(c); },
      remove(c) { this.classes.delete(c); },
      contains(c) { return this.classes.has(c); }
    }
  };
}
["qrShareCountdown", "qrShareCountdownText", "qrShareExpiredOverlay", "mapViewport"].forEach(id => {
  elements[id] = makeEl(id);
});

const storage = {};
const sandbox = {
  window: {
    location: { search: "", protocol: "file:" },
    close: () => {},
    sessionStorage: {
      getItem: (k) => (Object.prototype.hasOwnProperty.call(storage, k) ? storage[k] : null),
      setItem: (k, v) => { storage[k] = String(v); }
    }
  },
  document: {
    body: {
      firstChild: null,
      classList: { add: () => {}, remove: () => {} },
      insertBefore: () => {}
    },
    getElementById: (id) => elements[id] || null,
    addEventListener: () => {},
    hidden: false
  },
  URLSearchParams,
  Date,
  Math,
  Number,
  String,
  Boolean,
  isFinite,
  isNaN,
  setInterval: () => 1,
  clearInterval: () => {},
  console
};
vm.createContext(sandbox);
vm.runInContext(scriptCode, sandbox);

const { parseQrShareParams, formatQrRemaining } = sandbox.window;
assert.strictEqual(typeof parseQrShareParams, "function", "parseQrShareParams must be a function");
assert.strictEqual(typeof formatQrRemaining, "function", "formatQrRemaining must be a function");

const now = 1_700_000_000_000;

// 1. Android WebView (file: protocol, no query params) -> inactive
assert.deepStrictEqual(
  JSON.parse(JSON.stringify(parseQrShareParams("", now, "file:", null))),
  { active: false, expired: false, start: "", dest: "", exp: null, remainingMs: 0 }
);

// 2. Direct https: visit without ?exp= -> active with 30-min session expiry
const directWeb = parseQrShareParams("", now, "https:", now + 1_800_000);
assert.strictEqual(directWeb.active, true, "https: visit must activate mobile public mode & countdown");
assert.strictEqual(directWeb.expired, false);
assert.strictEqual(directWeb.exp, now + 1_800_000);
assert.strictEqual(directWeb.remainingMs, 1_800_000);

// 3. Valid future exp + start + dest
const future = now + 1_799_000;
const valid = parseQrShareParams(`?start=Main%20Entrance&dest=AI%20Lab%201&exp=${future}`, now, "https:", null);
assert.strictEqual(valid.active, true);
assert.strictEqual(valid.expired, false);
assert.strictEqual(valid.start, "Main Entrance");
assert.strictEqual(valid.dest, "AI Lab 1");
assert.strictEqual(valid.exp, future);
assert.strictEqual(valid.remainingMs, 1_799_000);

// 4. Past exp -> expired
const past = parseQrShareParams(`?dest=AI%20Lab%201&exp=${now - 1000}`, now, "https:", null);
assert.strictEqual(past.active, true);
assert.strictEqual(past.expired, true);
assert.strictEqual(past.remainingMs, 0);

// 5. Malformed / non-numeric / zero / negative exp -> expired
for (const bad of ["abc", "0", "-5", "NaN", "123abc", ""]) {
  const res = parseQrShareParams(`?dest=AI%20Lab%201&exp=${bad}`, now, "https:", null);
  assert.strictEqual(res.active, true, `exp=${bad} should be active`);
  assert.strictEqual(res.expired, true, `exp=${bad} should be expired`);
}

// 6. Special characters in room names
const special = parseQrShareParams(`?start=B%2FL2%20%26%20Hall&dest=Room%201%2B2&exp=${future}`, now, "https:", null);
assert.strictEqual(special.start, "B/L2 & Hall");
assert.strictEqual(special.dest, "Room 1+2");

// 7. Countdown formatting
assert.strictEqual(formatQrRemaining(1_799_000), "29:59");
assert.strictEqual(formatQrRemaining(1_800_000), "30:00");
assert.strictEqual(formatQrRemaining(61_000), "01:01");
assert.strictEqual(formatQrRemaining(0), "00:00");
assert.strictEqual(formatQrRemaining(-5_000), "00:00");

// 8. Mobile viewport lock invariant (prevents iOS Chrome/Safari 100vh top & bottom toolbar clipping)
assert.ok(
  /body\.h-screen\s*\{[^}]*position:\s*fixed/i.test(html),
  "body.h-screen must use position: fixed so mobile browser toolbars never clip top/bottom UI"
);
assert.ok(
  /body\.qr-public-mode[\s\S]*?\.right-floating-controls/i.test(html),
  "qr-public-mode must rearrange .right-floating-controls for mobile readability"
);

// 9. minSdk 23 XML check on dialog_qr_map.xml & activity_interactive_map.xml
for (const relXml of [
  "app/src/main/res/layout/dialog_qr_map.xml",
  "app/src/main/res/layout/activity_interactive_map.xml"
]) {
  const xmlContent = fs.readFileSync(path.join(rootDir, relXml), "utf8");
  assert.ok(!/android:paddingHorizontal\b/.test(xmlContent), `${relXml} must not use API 26+ paddingHorizontal`);
  assert.ok(!/android:paddingVertical\b/.test(xmlContent), `${relXml} must not use API 26+ paddingVertical`);
}

console.log("PASS: all QR share expiry, mobile viewport lock, & minSdk 23 checks passed");
