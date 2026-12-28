#!/usr/bin/env node
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const rootDir = path.resolve(__dirname, '..');
const htmlPath = path.join(rootDir, 'app/src/main/assets/ftmk_map.html');
const xmlPaths = [
  path.join(rootDir, 'app/src/main/res/layout/activity_interactive_map.xml'),
  path.join(rootDir, 'app/src/main/res/layout/activity_ftmk_map.xml'),
];

const failures = [];

function fail(msg) {
  failures.push(msg);
}

// 1. Check ftmk_map.html external CDN / font references
const html = fs.readFileSync(htmlPath, 'utf8');

if (/cdn\.tailwindcss\.com/i.test(html)) {
  fail('ftmk_map.html must not contain cdn.tailwindcss.com');
}
if (/fonts\.googleapis\.com/i.test(html)) {
  fail('ftmk_map.html must not contain fonts.googleapis.com');
}

// 2. Check inline <script> parses cleanly and avoids ES2017+/ES2020+ syntax
const scriptMatches = [];
const scriptRegex = /<script\b[^>]*>([\s\S]*?)<\/script>/gi;
let match;
while ((match = scriptRegex.exec(html)) !== null) {
  if (match[1].trim().length > 0) {
    scriptMatches.push(match[1]);
  }
}

if (scriptMatches.length === 0) {
  fail('ftmk_map.html has no inline <script> block to verify');
} else {
  scriptMatches.forEach((scriptBody, idx) => {
    try {
      new vm.Script(scriptBody, { filename: `ftmk_map.html#script-${idx}` });
    } catch (err) {
      fail(`ftmk_map.html inline <script> #${idx} syntax error: ${err.message}`);
    }

    const forbiddenJs = [
      { label: 'optional chaining (?.)', pattern: /\?\./ },
      { label: 'nullish coalescing (??)', pattern: /\?\?/ },
      { label: 'Array.prototype.flat (.flat()', pattern: /\.flat\(/ },
      { label: 'Object.entries(', pattern: /Object\.entries\(/ },
      { label: 'Object.values(', pattern: /Object\.values\(/ },
      { label: 'NodeList.forEach (querySelectorAll(...).forEach)', pattern: /querySelectorAll\([^)]*\)\s*\.forEach\(/ },
      { label: 'ES2016 Array/String .includes(', pattern: /\.includes\(/ },
    ];
    for (const check of forbiddenJs) {
      if (check.pattern.test(scriptBody)) {
        fail(`ftmk_map.html inline <script> #${idx} uses unsupported Android 6 syntax: ${check.label}`);
      }
    }
  });
}

// 3. Check <style> block for Android 6-unsafe CSS and required selectors
const styleMatch = html.match(/<style\b[^>]*>([\s\S]*?)<\/style>/i);
if (!styleMatch) {
  fail('ftmk_map.html has no <style> block');
} else {
  const css = styleMatch[1];
  const cssNoComments = css.replace(/\/\*[\s\S]*?\*\//g, '');
  if (/backdrop-filter/i.test(cssNoComments) || /-webkit-backdrop-filter/i.test(cssNoComments)) {
    fail('ftmk_map.html <style> must not rely on backdrop-filter');
  }
  if (/(?:^|[{;\s])gap\s*:/im.test(cssNoComments) || /(?:row|column)-gap\s*:/i.test(cssNoComments)) {
    fail('ftmk_map.html <style> must not use gap: inside flex/grid rules');
  }

  const requiredSelectors = [
    '.bg-slate-900',
    '.bg-sky-600',
    '.bg-amber-600',
    '.bg-emerald-600',
    '.text-emerald-400',
    '.cat-chip',
    '#btnToggle3D',
    '#btnModeStairs',
    '#btnModeLift',
    '#bottomActionBar',
    '#geoJsonModal',
  ];

  for (const sel of requiredSelectors) {
    const escaped = sel.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const selRegex = new RegExp(`(^|[,\\s}])${escaped}(?=[\\s.,:#{\\[>+~])`, 'm');
    if (!selRegex.test(css)) {
      fail(`ftmk_map.html <style> is missing explicit rule for ${sel}`);
    }
  }
}

// 4. Check XML layouts for API 26+ padding attributes
for (const xmlPath of xmlPaths) {
  const rel = path.relative(rootDir, xmlPath).replace(/\\/g, '/');
  const xml = fs.readFileSync(xmlPath, 'utf8');
  if (/android:paddingHorizontal\b/.test(xml)) {
    fail(`${rel} contains android:paddingHorizontal (requires API 26+, minSdk is 23)`);
  }
  if (/android:paddingVertical\b/.test(xml)) {
    fail(`${rel} contains android:paddingVertical (requires API 26+, minSdk is 23)`);
  }
}

if (failures.length > 0) {
  console.error('Android 6 compatibility check FAILED:');
  for (const f of failures) {
    console.error(`  - ${f}`);
  }
  process.exit(1);
}

console.log('Android 6 compatibility check PASSED (all checks green).');
process.exit(0);
