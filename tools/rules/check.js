// `npm run check:rules`: one command, same locally and in CI. Exit 1 on any broken rule.
// See the rule table in AGENTS.md. Proofs against real past mistakes: `npm run test:rules`.
'use strict';
const fs = require('fs');
const path = require('path');
const { lintFiles } = require('./lint');

const root = path.resolve(__dirname, '..', '..');
const read = (f) => fs.readFileSync(path.join(root, f), 'utf8');
const problems = [];

/** Default playback speed is 1.0. Sean has asked about this repeatedly. */
function speedProblems(settingsTs) {
  const out = [];
  const m = settingsTs.match(/const DEFAULT_DEFAULT_SPEED\s*(?::[^=]+)?=\s*([^;]+);/);
  if (!m) out.push('src/lib/settings.ts: DEFAULT_DEFAULT_SPEED is missing. Keep the single constant, set to 1.');
  else if (Number(m[1]) !== 1) out.push(`src/lib/settings.ts: DEFAULT_DEFAULT_SPEED is ${m[1].trim()}. The default playback speed is 1.0, never 0.5.`);
  if (/defaultSpeed\s*:\s*0?\.5\b/.test(settingsTs)) out.push('src/lib/settings.ts: defaultSpeed is a literal 0.5. Use DEFAULT_DEFAULT_SPEED (1).');
  return out;
}

/** An EAS iOS build must come from committed git (build 4 shipped old JS "without VCS"). */
function easProblems(easJson, workflowFiles) {
  const out = [];
  let eas = {};
  try { eas = JSON.parse(easJson); } catch { out.push('eas.json does not parse.'); }
  if (!eas.cli || eas.cli.requireCommit !== true) {
    out.push('eas.json: set "cli": { "requireCommit": true } so `eas build` refuses an uncommitted tree.');
  }
  for (const [name, text] of Object.entries(workflowFiles)) {
    if (/EAS_NO_VCS|--no-vcs/.test(text)) out.push(`${name}: remove EAS_NO_VCS / --no-vcs. Builds must archive the git commit, not the working directory.`);
  }
  return out;
}

/** Every energy number lives in backend/energy.py. The launch FAQ found four
 * different daily amounts (energy.py, its docstring, prod.env.example, a commit). */
function energyProblems(energyPy, energyTs, envExample) {
  const out = [];
  const pyDefault = (name, env) => {
    const m = energyPy.match(new RegExp(`^${name}\\s*=\\s*int\\(os\\.getenv\\("${env}",\\s*"(\\d+)"\\)\\)`, 'm'));
    return m ? Number(m[1]) : null;
  };
  const daily = pyDefault('DAILY_UNITS', 'SHADOW_DAILY_UNITS');
  const refill = pyDefault('REFILL_UNITS', 'SHADOW_REFILL_UNITS');
  if (daily === null || refill === null) out.push('backend/energy.py: DAILY_UNITS and REFILL_UNITS must stay int(os.getenv("SHADOW_...", "N")) with a default.');
  const tsConst = (name) => {
    const m = energyTs.match(new RegExp(`const ${name}\\s*=\\s*(\\d+);`));
    return m ? Number(m[1]) : null;
  };
  if (daily !== null && tsConst('DEV_MAX') !== daily) out.push(`src/lib/energy.ts: DEV_MAX is ${tsConst('DEV_MAX')}, backend/energy.py DAILY_UNITS is ${daily}.`);
  if (refill !== null && tsConst('DEV_REFILL') !== refill) out.push(`src/lib/energy.ts: DEV_REFILL is ${tsConst('DEV_REFILL')}, backend/energy.py REFILL_UNITS is ${refill}.`);
  const pairs = (text) => Object.fromEntries([...text.matchAll(/["']?(\w+)["']?\s*:\s*(\d+)/g)].map((m) => [m[1], Number(m[2])]));
  const pyPrices = energyPy.match(/^PRICES\s*=\s*\{([^}]*)\}/m);
  const tsPrices = energyTs.match(/const FALLBACK_PRICES[^=]*=\s*\{([^}]*)\}/);
  if (!pyPrices || !tsPrices) out.push('PRICES in backend/energy.py or FALLBACK_PRICES in src/lib/energy.ts is missing.');
  else {
    const a = pairs(pyPrices[1]);
    const b = pairs(tsPrices[1]);
    const keys = [...new Set([...Object.keys(a), ...Object.keys(b)])].sort();
    const diff = keys.filter((k) => a[k] !== b[k]);
    if (diff.length) out.push(`src/lib/energy.ts FALLBACK_PRICES differs from backend/energy.py PRICES on ${diff.join(', ')}.`);
  }
  for (const env of ['SHADOW_DAILY_UNITS', 'SHADOW_REFILL_UNITS', 'SHADOW_WELCOME_GRANT', 'SHADOW_GLOBAL_DAILY_UNITS']) {
    if (new RegExp(`^\\s*${env}\\s*=`, 'm').test(envExample)) out.push(`backend/prod.env.example sets ${env}. Change the default in backend/energy.py instead.`);
  }
  return out;
}

/** The support packs: the same table in backend/iap.py and src/constants/iap.ts. */
function packProblems(iapPy, iapTs) {
  const py = {};
  for (const m of iapPy.matchAll(/"(build\.sean\.echotail\.\w+)":\s*\{"amount":\s*(\d+),\s*"usd_cents":\s*(\d+)\}/g)) py[m[1]] = `${m[2]}/${m[3]}`;
  const ts = {};
  for (const m of iapTs.matchAll(/id:\s*'(build\.sean\.echotail\.\w+)',\s*amount:\s*(\d+),\s*usd_cents:\s*(\d+)/g)) ts[m[1]] = `${m[2]}/${m[3]}`;
  if (!Object.keys(py).length || !Object.keys(ts).length) return ['PACKS in backend/iap.py or src/constants/iap.ts could not be read.'];
  const ids = [...new Set([...Object.keys(py), ...Object.keys(ts)])].sort();
  const diff = ids.filter((id) => py[id] !== ts[id]);
  return diff.length ? [`support packs differ between backend/iap.py and src/constants/iap.ts: ${diff.join(', ')}`] : [];
}

async function main() {
  problems.push(...speedProblems(read('src/lib/settings.ts')));
  const wf = {};
  const wfDir = path.join(root, '.github', 'workflows');
  if (fs.existsSync(wfDir)) for (const f of fs.readdirSync(wfDir)) wf[`.github/workflows/${f}`] = fs.readFileSync(path.join(wfDir, f), 'utf8');
  wf['package.json'] = read('package.json');
  problems.push(...easProblems(read('eas.json'), wf));
  problems.push(...energyProblems(read('backend/energy.py'), read('src/lib/energy.ts'), read('backend/prod.env.example')));
  problems.push(...packProblems(read('backend/iap.py'), read('src/constants/iap.ts')));

  // Lint rules. A baseline lets old violations stand and fails only when a file gets more.
  const baseline = JSON.parse(read('tools/rules/baseline.json'));
  const found = await lintFiles(['src']);
  const counts = {};
  const sample = {};
  for (const m of found) {
    const key = `${m.ruleId}|${path.relative(root, m.file)}`;
    counts[key] = (counts[key] || 0) + 1;
    (sample[key] ||= []).push(m);
  }
  if (process.argv.includes('--update-baseline')) {
    fs.writeFileSync(path.join(root, 'tools/rules/baseline.json'), JSON.stringify(counts, null, 2) + '\n');
    console.log('baseline written');
    return;
  }
  for (const [key, n] of Object.entries(counts)) {
    if (n > (baseline[key] || 0)) {
      for (const m of sample[key]) problems.push(`${path.relative(root, m.file)}:${m.line} [${m.ruleId}] ${m.message}`);
    }
  }
  const stale = Object.keys(baseline).filter((k) => !(k in counts));
  if (stale.length) console.log(`note: ${stale.length} baseline entries are fixed, run \`node tools/rules/check.js --update-baseline\` to shrink it`);
}

module.exports = { speedProblems, easProblems, energyProblems, packProblems };

if (require.main === module) {
  main().then(() => {
    if (problems.length) {
      console.error(problems.map((p) => `  ${p}`).join('\n'));
      console.error(`\ncheck:rules failed (${problems.length}).`);
      process.exit(1);
    }
    console.log('check:rules ok');
  });
}
