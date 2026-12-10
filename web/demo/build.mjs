// Builds the static web demo into dist/web-demo/. It reads the starter phrase
// islands the backend already ships (backend/starter/phrases/<lang>/<topic>)
// and copies only what the page needs, so the audio is never duplicated in git.
//
//   node web/demo/build.mjs            build
//   node web/demo/build.mjs --serve    build, then serve on 127.0.0.1:8090
import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { dirname, extname, join, normalize, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, '../..');
const out = join(root, 'dist/web-demo');
const phrases = join(root, 'backend/starter/phrases');

const TOPIC = 'greetings';
const LANGUAGES = [
  { code: 'ja', label: '日本語' },
  { code: 'es', label: 'Español' },
  { code: 'en', label: 'English' },
];

rmSync(out, { recursive: true, force: true });
mkdirSync(out, { recursive: true });
for (const f of ['index.html', 'demo.css', 'demo.js']) cpSync(join(here, f), join(out, f));

const manifest = { topic: TOPIC, languages: [] };
for (const { code, label } of LANGUAGES) {
  const src = join(phrases, code, TOPIC);
  const island = JSON.parse(readFileSync(join(src, 'island.json'), 'utf8'));
  const dest = join(out, 'audio', code);
  mkdirSync(dest, { recursive: true });
  const lines = island.lines.map((line, i) => {
    cpSync(join(src, `${i}.wav`), join(dest, `${i}.wav`));
    return {
      text: line.ja,
      gloss: line.gloss?.en || '',
      duration: line.duration,
      audio: `audio/${code}/${i}.wav`,
      words: (line.words || []).map((w) => ({ text: w.text, start: w.start, end: w.end })),
    };
  });
  manifest.languages.push({ code, label, lines });
}
writeFileSync(join(out, 'lines.json'), JSON.stringify(manifest));
console.log(`web demo built in ${out}`);

if (process.argv.includes('--serve')) {
  const types = { '.html': 'text/html', '.css': 'text/css', '.js': 'text/javascript', '.json': 'application/json', '.wav': 'audio/wav' };
  const port = Number(process.env.PORT || 8090);
  createServer((req, res) => {
    const path = normalize(decodeURIComponent(new URL(req.url, 'http://x').pathname)).replace(/^(\.\.[/\\])+/, '');
    const file = join(out, path.endsWith('/') ? join(path, 'index.html') : path);
    try {
      const body = readFileSync(file);
      res.writeHead(200, { 'content-type': types[extname(file)] || 'application/octet-stream' });
      res.end(body);
    } catch {
      res.writeHead(404).end('not found');
    }
  }).listen(port, '127.0.0.1', () => console.log(`serving on http://127.0.0.1:${port}/`));
}
