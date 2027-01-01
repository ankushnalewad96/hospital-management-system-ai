# Clinic voice bot demo

A browser voice bot that answers an invented dental clinic's phone and books a visit.

- `site/index.html`: the page, microphone and voice handling (browser Web Speech API)
- `site/engine.js`: the conversation and diary logic. It follows rules, with no language model, no keys and no cost per call
- `test.js`: run `node test.js` (add `-v` to read the calls)

To run it: `python3 -m http.server -d site`, then open http://localhost:8000 in Chrome. On the web it needs HTTPS for the microphone.

Written from scratch, with no third-party code. Fonts come from Google Fonts.
The clinic, prices and diary are invented. Nothing is sent or saved.
