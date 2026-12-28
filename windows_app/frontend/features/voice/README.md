# Experimental voice interface

This folder contains the Desktop client for voice operations:

- `index.js` — page, state, microphone handlers, WAV processing, and local playback;
- `api.js` — loopback client for `/api/voice/*`;
- `voice.css` — page styles and the experimental feature notice.

The feature remains experimental: synthetic UI/API checks do not verify microphones, audio devices, or voice models on target systems. The server implementation and routes remain in `web_app.py`. See the [user setup guide](../../../../docs/guides/VOICE_SETUP_EN.md).
