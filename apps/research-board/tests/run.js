// Runs every *.test.js and compares its output with tests/expected/<name>.txt.
//   node tests/run.js            run all
//   node tests/run.js --update   accept the current output as expected
//   node tests/run.js features   run one
const { execFileSync } = require('child_process'), fs = require('fs'), path = require('path');
const upd = process.argv.includes('--update'), only = process.argv.slice(2).filter(a => !a.startsWith('--'));
const exp = path.join(__dirname, 'expected'); fs.mkdirSync(exp, { recursive: true });
let fail = 0;
for (const f of fs.readdirSync(__dirname).filter(f => f.endsWith('.test.js')).sort()) {
  const name = f.replace('.test.js', ''); if (only.length && !only.includes(name)) continue;
  let out; try { out = execFileSync('node', [path.join(__dirname, f)], { encoding: 'utf8', timeout: 180000 }); } catch (e) { out = (e.stdout || '') + '\nCRASH ' + e.message; }
  out = out.replace(/[ \t]+$/gm, '').replace(/\d{13}/g, 'TIME').replace(/(?<![0-9a-z])(?=[a-z]*\d)(?=\d*[a-z])[0-9a-z]{10}(?![0-9a-z])/g, 'ID');
  const file = path.join(exp, name + '.txt');
  if (upd) { fs.writeFileSync(file, out); console.log('updated', name); continue; }
  const want = fs.existsSync(file) ? fs.readFileSync(file, 'utf8') : null;
  const ok = want === out && !/CRASH/.test(out);
  if (!ok) { fail++; console.log('FAIL', name); console.log(out); } else console.log('pass', name);
}
process.exit(fail ? 1 : 0);
