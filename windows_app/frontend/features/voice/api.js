const csrf = document.querySelector('meta[name="b1-csrf"]')?.content;

export async function getLiveVoiceStatus() {
  const response = await fetch('/api/voice/status', {cache:'no-store'});
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
  return result;
}

export async function transcribeLiveVoice(audioData) {
  const response = await fetch('/api/voice/transcribe', {
    method:'POST', headers:{'Content-Type':'application/json', 'X-CSRF-Token':csrf},
    body:JSON.stringify({audio_data:audioData}),
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
  return result;
}

export async function synthesizeLiveSpeech(text, voice = '') {
  const response = await fetch('/api/voice/speech', {
    method:'POST', headers:{'Content-Type':'application/json', 'X-CSRF-Token':csrf},
    body:JSON.stringify({text, voice}),
  });
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    throw new Error(result.error || `HTTP ${response.status}`);
  }
  const blob = await response.blob();
  if (!blob.size || blob.size > 32 * 1024 * 1024) throw new Error('Локальная модель вернула пустой или слишком большой аудиофайл.');
  return blob;
}
