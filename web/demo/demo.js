// One shadowing loop in the browser: listen to a starter line, record yourself,
// then compare the two shapes and lengths. Plain script, no build step, no
// network after load: the recording stays in memory and is never uploaded.
(() => {
  const $ = (id) => document.getElementById(id);
  const el = {
    langs: $('langs'), line: $('line'), gloss: $('gloss'), count: $('count'), sweep: $('sweep'),
    listen: $('listen'), record: $('record'), recordLabel: $('recordLabel'), compare: $('compare'),
    hint: $('hint'), panel: $('comparePanel'), wave: $('wave'), timing: $('timing'),
  };
  const css = getComputedStyle(document.documentElement);
  const colour = (name) => css.getPropertyValue(name).trim();

  let data = null;
  let lang = 0;
  let index = 0;
  let speed = 1;
  let model = null; // HTMLAudioElement for the current line
  let take = null; // { url, buffer } for the learner's last recording
  let recorder = null;
  let recordTimer = 0;
  let ctx = null;
  let frame = 0;
  let generation = 0; // bumped by stopAll so stale playback or recordings drop out

  const audioCtx = () => (ctx ||= new AudioContext());
  const current = () => data.languages[lang].lines[index];
  const setHint = (text) => { el.hint.textContent = text; };

  function renderLangs() {
    el.langs.replaceChildren(...data.languages.map((l, i) => {
      const b = document.createElement('button');
      b.textContent = l.label;
      b.lang = l.code;
      b.className = i === lang ? 'on' : '';
      b.onclick = () => { lang = i; index = 0; renderLangs(); loadLine(); };
      return b;
    }));
  }

  function loadLine() {
    stopAll();
    const line = current();
    const lines = data.languages[lang].lines;
    el.count.textContent = `${index + 1} / ${lines.length}`;
    el.line.lang = data.languages[lang].code;
    el.line.replaceChildren(...line.words.map((w, i) => {
      const s = document.createElement('span');
      s.className = 'w';
      // Japanese has no spaces between words; the others do.
      s.textContent = w.text + (el.line.lang === 'ja' || i === line.words.length - 1 ? '' : ' ');
      return s;
    }));
    el.gloss.textContent = line.gloss;
    model = new Audio(line.audio);
    model.preload = 'auto';
    model.preservesPitch = true;
    take = null;
    el.compare.disabled = true;
    el.panel.hidden = true;
    el.sweep.style.width = '0';
    el.recordLabel.textContent = 'Say it';
    setHint('Tap Listen, then say the line back the same way.');
  }

  function lightWords(t) {
    const words = current().words;
    el.line.querySelectorAll('.w').forEach((s, i) => {
      const w = words[i]; // undefined while a line change swaps the spans
      s.classList.toggle('lit', Boolean(w) && t >= w.start && t < w.end);
    });
  }

  function stopAll() {
    generation++;
    cancelAnimationFrame(frame);
    if (model) { model.pause(); model.currentTime = 0; }
    if (recorder && recorder.state === 'recording') recorder.stop();
    document.querySelectorAll('audio.playing').forEach((a) => a.pause());
    ['listen', 'record', 'compare'].forEach((k) => el[k].classList.remove('on'));
    el.sweep.classList.remove('rec');
    lightWords(-1);
  }

  /** Plays an audio element to its end; resolves when it stops. */
  function play(audio, { highlight = false, button = null } = {}) {
    return new Promise((resolve) => {
      audio.currentTime = 0;
      if (button) button.classList.add('on');
      const tick = () => {
        const d = audio.duration || current().duration;
        el.sweep.style.width = `${Math.min(100, (audio.currentTime / d) * 100)}%`;
        if (highlight) lightWords(audio.currentTime);
        frame = requestAnimationFrame(tick);
      };
      const done = () => {
        cancelAnimationFrame(frame);
        if (highlight) lightWords(-1);
        if (button) button.classList.remove('on');
        audio.onended = audio.onpause = null;
        resolve();
      };
      audio.onended = done;
      audio.onpause = done;
      audio.play().then(tick, done);
    });
  }

  async function listen() {
    if (recorder && recorder.state === 'recording') return;
    stopAll();
    model.playbackRate = speed;
    setHint('Listen to the rhythm, then tap Say it.');
    await play(model, { highlight: true, button: el.listen });
  }

  async function toggleRecord() {
    if (recorder && recorder.state === 'recording') { recorder.stop(); return; }
    stopAll();
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    } catch {
      setHint('The microphone is blocked. Allow it in the address bar and try again.');
      return;
    }
    const chunks = [];
    recorder = new MediaRecorder(stream);
    recorder.ondataavailable = (e) => chunks.push(e.data);
    const limit = (current().duration / speed) * 2 + 1.5;
    const started = performance.now();
    const mine = generation;
    recorder.onstop = async () => {
      clearInterval(recordTimer);
      stream.getTracks().forEach((t) => t.stop());
      if (mine !== generation) return; // stopped by a line change, not by Stop
      el.record.classList.remove('on');
      el.sweep.classList.remove('rec');
      el.recordLabel.textContent = 'Say it again';
      const blob = new Blob(chunks, { type: recorder.mimeType });
      try {
        const buffer = await audioCtx().decodeAudioData(await blob.arrayBuffer());
        if (take) URL.revokeObjectURL(take.url);
        take = { url: URL.createObjectURL(blob), buffer };
        el.compare.disabled = false;
        setHint('Got it. Tap Compare to see how close you were.');
      } catch {
        setHint('That recording could not be read. Try again.');
      }
    };
    recorder.start();
    el.record.classList.add('on');
    el.sweep.classList.add('rec');
    el.recordLabel.textContent = 'Stop';
    setHint('Recording. Say the line, then tap Stop.');
    recordTimer = setInterval(() => {
      const t = (performance.now() - started) / 1000;
      el.sweep.style.width = `${Math.min(100, (t / limit) * 100)}%`;
      if (t >= limit && recorder.state === 'recording') recorder.stop();
    }, 50);
  }

  /** RMS envelope in `bins` steps over [from, to) seconds of a buffer. */
  function envelope(buffer, from, to, bins) {
    const ch = buffer.getChannelData(0);
    const rate = buffer.sampleRate;
    const out = new Float32Array(bins);
    const step = ((to - from) * rate) / bins;
    for (let b = 0; b < bins; b++) {
      const s = Math.floor(from * rate + b * step);
      const e = Math.min(ch.length, Math.floor(s + step));
      let sum = 0;
      for (let i = s; i < e; i++) sum += ch[i] * ch[i];
      out[b] = e > s ? Math.sqrt(sum / (e - s)) : 0;
    }
    return out;
  }

  /** Start and end of the voiced part: where the envelope clears 12% of its peak. */
  function voiced(buffer) {
    const win = 0.02;
    const env = envelope(buffer, 0, buffer.duration, Math.max(1, Math.floor(buffer.duration / win)));
    const peak = Math.max(...env);
    const gate = peak * 0.12;
    let a = env.findIndex((v) => v > gate);
    let b = env.length - 1;
    while (b > a && env[b] <= gate) b--;
    if (a < 0) a = 0;
    return { start: a * win, end: Math.min(buffer.duration, (b + 1) * win) };
  }

  async function compare() {
    if (!take) return;
    stopAll();
    const response = await fetch(current().audio);
    const modelBuf = await audioCtx().decodeAudioData(await response.arrayBuffer());
    const m = voiced(modelBuf);
    const y = voiced(take.buffer);
    const mLen = m.end - m.start;
    const yLen = y.end - y.start;

    const diff = Math.round(((yLen - mLen) / mLen) * 100);
    let verdict = 'Same pace as the model.';
    if (diff > 8) verdict = `You took ${diff}% longer. Try to keep up with the model.`;
    else if (diff < -8) verdict = `You were ${-diff}% quicker. Slow down to match the model.`;
    el.timing.textContent = `Model ${mLen.toFixed(2)} s, you ${yLen.toFixed(2)} s. ${verdict}`;
    el.panel.hidden = false; // shown first so the canvas has a width to draw at
    drawWaves(modelBuf, m, take.buffer, y, Math.max(mLen, yLen));
    el.compare.classList.add('on');
    setHint('Play them back to back, then try again or move to the next line.');
    el.panel.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }

  function drawWaves(mBuf, m, yBuf, y, span) {
    const c = el.wave;
    const dpr = window.devicePixelRatio || 1;
    const w = c.clientWidth * dpr;
    const h = c.clientWidth * (200 / 640) * dpr;
    c.width = w;
    c.height = h;
    const g = c.getContext('2d');
    g.clearRect(0, 0, w, h);
    const bars = 96;
    const gap = w / bars;
    const lane = h / 2 - 6 * dpr;
    const lanes = [
      { buf: mBuf, v: m, mid: h / 4, colour: colour('--listen') },
      { buf: yBuf, v: y, mid: (3 * h) / 4, colour: colour('--speak') },
    ];
    g.strokeStyle = 'rgba(255,255,255,0.10)';
    g.beginPath(); g.moveTo(0, h / 2); g.lineTo(w, h / 2); g.stroke();
    for (const { buf, v, mid, colour: fill } of lanes) {
      // Both lanes share one time axis starting at each voice's onset, so a
      // longer take really draws longer.
      const n = Math.max(1, Math.round(bars * ((v.end - v.start) / span)));
      const env = envelope(buf, v.start, v.end, n);
      const peak = Math.max(...env) || 1;
      g.fillStyle = fill;
      for (let i = 0; i < n; i++) {
        const bh = Math.max(2 * dpr, (env[i] / peak) * lane * 0.9);
        const x = i * gap + gap * 0.2;
        g.beginPath();
        g.roundRect(x, mid - bh / 2, gap * 0.6, bh, gap * 0.3);
        g.fill();
      }
    }
  }

  async function replay(which) {
    stopAll();
    const mine = new Audio(take.url);
    mine.classList.add('playing');
    model.playbackRate = 1;
    const run = generation;
    if (which !== 'me') await play(model, { highlight: true, button: el.listen });
    if (which === 'both') await new Promise((r) => setTimeout(r, 350));
    if (which !== 'model' && run === generation) await play(mine, { button: el.record });
  }

  function bind() {
    el.listen.onclick = listen;
    el.record.onclick = toggleRecord;
    el.compare.onclick = compare;
    $('prev').onclick = () => { index = (index + data.languages[lang].lines.length - 1) % data.languages[lang].lines.length; loadLine(); };
    $('next').onclick = () => { index = (index + 1) % data.languages[lang].lines.length; loadLine(); };
    $('playModel').onclick = () => replay('model');
    $('playMe').onclick = () => replay('me');
    $('playBoth').onclick = () => replay('both');
    document.querySelectorAll('.speed button').forEach((b) => {
      b.onclick = () => {
        speed = Number(b.dataset.speed);
        document.querySelectorAll('.speed button').forEach((o) => o.classList.toggle('on', o === b));
      };
    });
  }

  fetch('lines.json')
    .then((r) => r.json())
    .then((json) => {
      data = json;
      if (!window.MediaRecorder) setHint('This browser cannot record. Try a recent Chrome, Safari or Firefox.');
      bind();
      renderLangs();
      loadLine();
    });
})();
