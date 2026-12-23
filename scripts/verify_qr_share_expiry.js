const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const htmlPath = path.join(__dirname, "..", "app", "src", "main", "assets", "ftmk_map.html");
const html = fs.readFileSync(htmlPath, "utf8");

// Extract the QR share helper script block
const match = html.match(/<script\s+id="qr-share-controller">([\s\S]*?)<\/script>/);
if (!match) {
  console.error("FAIL: <script id=\"qr-share-controller\"> not found in ftmk_map.html");
  process.exit(1);
}

const scriptCode = match[1];

// Minimal DOM stub so we can load the script safely in Node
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

const sandbox = {
  window: {
    location: { search: "" },
    close: () => {}
  },
  document: {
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

// 1. No query params -> inactive
assert.deepStrictEqual(
  JSON.parse(JSON.stringify(parseQrShareParams("", now))),
  { active: false, expired: false, start: "", dest: "", exp: null, remainingMs: 0 }
);

// 2. Valid future exp + start + dest
const future = now + 1_799_000;
const valid = parseQrShareParams(`?start=Main%20Entrance&dest=AI%20Lab%201&exp=${future}`, now);
assert.strictEqual(valid.active, true);
assert.strictEqual(valid.expired, false);
assert.strictEqual(valid.start, "Main Entrance");
assert.strictEqual(valid.dest, "AI Lab 1");
assert.strictEqual(valid.exp, future);
assert.strictEqual(valid.remainingMs, 1_799_000);

// 3. Past exp -> expired
const past = parseQrShareParams(`?dest=AI%20Lab%201&exp=${now - 1000}`, now);
assert.strictEqual(past.active, true);
assert.strictEqual(past.expired, true);
assert.strictEqual(past.remainingMs, 0);

// 4. Malformed / non-numeric / zero / negative exp -> expired
for (const bad of ["abc", "0", "-5", "NaN", "123abc", ""]) {
  const res = parseQrShareParams(`?dest=AI%20Lab%201&exp=${bad}`, now);
  assert.strictEqual(res.active, true, `exp=${bad} should be active`);
  assert.strictEqual(res.expired, true, `exp=${bad} should be expired`);
}

// 5. Special characters in room names
const special = parseQrShareParams(`?start=B%2FL2%20%26%20Hall&dest=Room%201%2B2&exp=${future}`, now);
assert.strictEqual(special.start, "B/L2 & Hall");
assert.strictEqual(special.dest, "Room 1+2");

// 6. Countdown formatting
assert.strictEqual(formatQrRemaining(1_799_000), "29:59");
assert.strictEqual(formatQrRemaining(1_800_000), "30:00");
assert.strictEqual(formatQrRemaining(61_000), "01:01");
assert.strictEqual(formatQrRemaining(0), "00:00");
assert.strictEqual(formatQrRemaining(-5_000), "00:00");

console.log("PASS: all QR share expiry & param parsing checks passed");
