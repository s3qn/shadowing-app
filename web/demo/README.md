# Web demo

A static page that runs one shadowing loop with no sign-up: listen to a starter
line, record yourself in the browser, then compare. Nothing is uploaded; the
recording stays in the page's memory.

```bash
npm run web-demo        # builds dist/web-demo/ and serves it on 127.0.0.1:8090
node web/demo/build.mjs # build only
```

The build copies the greetings lines for Japanese, Spanish and English from
`backend/starter/phrases/`, so the audio lives in one place. `dist/web-demo/`
is plain files and can sit on any static host. Browsers only allow the
microphone on HTTPS or localhost.

Compare shows both voices' loudness shapes on one time axis, starting where
each voice starts, and how much longer or shorter the learner's take was. It
does no speech recognition; the app does that with the backend.
