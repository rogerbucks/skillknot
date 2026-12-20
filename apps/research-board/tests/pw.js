// Shared test setup: finds Playwright, makes a scratch folder holding the mock runtime.
const fs = require('fs'), os = require('os'), path = require('path');
let pw;
try { pw = require('playwright'); } catch (e) { pw = require('/opt/node-tools/node_modules/playwright'); }
const out = fs.mkdtempSync(path.join(os.tmpdir(), 'rb-test-'));
fs.copyFileSync(path.join(__dirname, 'mock.js'), path.join(out, 'mock.js'));
module.exports = { chromium: pw.chromium, out };
