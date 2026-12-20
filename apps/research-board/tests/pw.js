// Shared test setup: finds Playwright, makes a scratch folder holding the mock runtime.
const fs = require('fs'), os = require('os'), path = require('path');
let pw;
try { pw = require('playwright'); } catch (e) {
  if (!process.env.PLAYWRIGHT_PATH) throw new Error('Playwright not found: install it, or set PLAYWRIGHT_PATH to its folder');
  pw = require(process.env.PLAYWRIGHT_PATH);
}
const out = fs.mkdtempSync(path.join(os.tmpdir(), 'rb-test-'));
fs.copyFileSync(path.join(__dirname, 'mock.js'), path.join(out, 'mock.js'));
module.exports = { chromium: pw.chromium, out };
