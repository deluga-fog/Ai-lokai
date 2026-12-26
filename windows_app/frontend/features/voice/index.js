import { desktopLive, liveTelemetry } from '../../services/desktop-live.js';
import { escapeHtml, notice } from '../../components/ui.js';
import { getLiveVoiceStatus, transcribeLiveVoice, synthesizeLiveSpeech } from './api.js';

let liveVoiceCapabilities = null, liveVoiceRecorder = null, liveVoiceStream = null, liveVoiceChunks = [];
let liveVoiceRecording = false, liveVoiceStopping = false, liveVoiceBusy = false, liveVoiceMaxTimer = null;
let liveVoiceObjectUrl = '', liveVoiceTranscript = '';
let navigateToPage = () => {};
let voiceEventsBound = false;

export function liveVoicePage() {
  return `<section class="section-screen live-voice"><h1>Голос · экспериментально</h1>
    <aside class="voice-experimental-note" role="note"><strong>Экспериментальная функция · работа пока не подтверждена.</strong><p>Ответ локального API показывает только заявленные возможности сервера и не подтверждает работу микрофона, распознавания, озвучки или аудиоустройств на этой системе.</p></aside>
    <p>Интерфейс для проверки локального распознавания и озвучки через текущий KoboldCpp. Запись с микрофона отправляется только на loopback API этого компьютера. Операции не добавляются в историю чата без отдельного действия.</p>
    <section class="settings-card"><h2>Возможности локального сервера</h2><p id="live-voice-capability-status" role="status" aria-live="polite">Ожидаю ответ локального API…</p><p id="live-voice-capability-detail"></p><button type="button" id="live-voice-refresh">Проверить снова</button></section>
    <section class="settings-card"><h2>Распознать речь</h2>
      <p>Доступ к микрофону запрашивается только после нажатия. Максимум записи — 2 минуты; браузер локально преобразует её в WAV 16 кГц, затем текст можно проверить и вручную вставить в чат.</p>
      <button type="button" id="live-voice-record" disabled>Начать запись</button><p id="live-voice-record-status" role="status" aria-live="polite">Ожидание проверки.</p>
      <label for="live-voice-transcript">Распознанный текст · можно отредактировать</label>
      <textarea id="live-voice-transcript" rows="5" maxlength="8000" autocomplete="off">${escapeHtml(liveVoiceTranscript)}</textarea>
      <button type="button" id="live-voice-use-transcript" disabled>Вставить в черновик чата</button>
    </section>
    <section class="settings-card"><h2>Озвучить текст</h2>
      <form id="live-voice-tts"><label for="live-voice-text">Текст (до 8 000 символов)</label><textarea id="live-voice-text" name="text" rows="6" maxlength="8000" placeholder="Введите текст или вставьте ответ чата"></textarea>
        <div class="live-voice-actions"><button type="button" id="live-voice-last-answer">Вставить последний ответ чата</button><label for="live-voice-speaker">Голос</label><select id="live-voice-speaker" name="voice"><option value="">Авто</option></select><button type="submit" id="live-voice-speak" disabled>Синтезировать локально</button></div>
      </form><p id="live-voice-speech-status" role="status" aria-live="polite">Ожидание проверки.</p><audio id="live-voice-audio" controls preload="none" hidden></audio>
    </section>
    <p class="local-models-caveat">Реальная доступность зависит от версии KoboldCpp и вручную установленных voice-моделей. Desktop не скачивает модели, не обращается к облаку, не сохраняет запись и не отправляет распознанный текст в чат автоматически. Используются устройства ввода/вывода Windows/WebView2 по умолчанию; отдельного выбора устройств в legacy web UI не было. На целевой машине разрешения, микрофон и аудиовыход нужно проверить отдельно.</p>
  </section>`;
}
function liveVoiceIsChatBusy() {
  const snapshot = liveTelemetry().snapshot;
  return Boolean(snapshot?.active || snapshot?.state?.busy || snapshot?.state?.voice_busy);
}
export function syncLiveVoiceUi() {
  const record = document.getElementById('live-voice-record');
  if (!record) return;
  const caps = liveVoiceCapabilities;
  const busy = liveVoiceBusy || liveVoiceRecording || liveVoiceStopping || liveVoiceIsChatBusy();
  const canTranscribe = Boolean(caps?.ready) && caps.transcribe !== false;
  const canSpeak = Boolean(caps?.ready) && caps.tts !== false;
  record.textContent = liveVoiceRecording ? 'Остановить и распознать' : 'Начать запись';
  record.disabled = liveVoiceStopping || (!liveVoiceRecording && (!canTranscribe || busy));
  const transcript = document.getElementById('live-voice-transcript');
  const useTranscript = document.getElementById('live-voice-use-transcript');
  if (useTranscript) useTranscript.disabled = !transcript?.value.trim() || busy;
  const text = document.getElementById('live-voice-text');
  const speak = document.getElementById('live-voice-speak');
  if (text) text.disabled = liveVoiceBusy || liveVoiceStopping;
  if (speak) speak.disabled = !canSpeak || busy || !text?.value.trim();
  const speaker = document.getElementById('live-voice-speaker');
  if (speaker) speaker.disabled = !canSpeak || liveVoiceBusy || liveVoiceStopping;
  const lastAnswer = document.getElementById('live-voice-last-answer');
  if (lastAnswer) lastAnswer.disabled = !liveTelemetry().snapshot?.state?.messages?.some(message => message?.role === 'assistant');
}
function setLiveVoiceStatus(id, message, error = false) {
  const target = document.getElementById(id);
  if (!target?.isConnected) return;
  target.textContent = String(message || '');
  target.classList.toggle('error', Boolean(error));
}
function updateLiveVoiceSpeakers(voices = []) {
  const select = document.getElementById('live-voice-speaker');
  if (!select) return;
  let saved = '';
  try { saved = localStorage.getItem('ai-lokai-desktop-voice-speaker') || ''; } catch (_) { /* optional preference */ }
  select.replaceChildren();
  const automatic = document.createElement('option'); automatic.value = ''; automatic.textContent = 'Авто'; select.append(automatic);
  const seen = new Set(['']);
  for (const entry of Array.isArray(voices) ? voices : []) {
    const name = typeof entry === 'string' ? entry : String(entry?.voice_id || entry?.id || entry?.name || entry?.voice || '');
    if (!name || name.length > 120 || /[\u0000-\u001f]/.test(name) || seen.has(name)) continue;
    seen.add(name);
    const option = document.createElement('option'); option.value = name; option.textContent = name; select.append(option);
  }
  select.value = seen.has(saved) ? saved : '';
}
export async function mountLiveVoice() {
  const status = document.getElementById('live-voice-capability-status');
  if (!status) return;
  status.textContent = 'Проверяю loopback API; фактическая работа устройства не подтверждается…';
  try {
    const caps = await getLiveVoiceStatus();
    if (!status.isConnected) return;
    liveVoiceCapabilities = caps;
    status.textContent = caps.ready
      ? 'Ответ локального API получен; реальная работа не проверена.'
      : 'Локальный API не подтвердил доступность голосовых возможностей.';
    const supported = value => value === true ? 'заявлено сервером' : value === false ? 'сервер сообщает: не загружено' : 'не проверено';
    const detail = document.getElementById('live-voice-capability-detail');
    if (detail) detail.textContent = `Распознавание: ${supported(caps.transcribe)} · озвучка: ${supported(caps.tts)}${caps.version ? ` · KoboldCpp ${caps.version}` : ''}`;
    updateLiveVoiceSpeakers(caps.voices || []);
  } catch (error) {
    liveVoiceCapabilities = null;
    if (status.isConnected) status.textContent = `Проверка API не удалась; работоспособность не подтверждена. ${error?.message || ''}`.trim();
    const detail = document.getElementById('live-voice-capability-detail');
    if (detail) detail.textContent = '';
  }
  syncLiveVoiceUi();
}
function writeVoiceWav16(samples, sampleRate = 16000) {
  if (!samples?.length) throw new Error('Запись пуста.');
  const dataBytes = samples.length * 2;
  const buffer = new ArrayBuffer(44 + dataBytes), view = new DataView(buffer);
  const writeString = (offset, value) => { for (let i = 0; i < value.length; i++) view.setUint8(offset + i, value.charCodeAt(i)); };
  writeString(0, 'RIFF'); view.setUint32(4, 36 + dataBytes, true); writeString(8, 'WAVE');
  writeString(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true);
  view.setUint16(22, 1, true); view.setUint32(24, sampleRate, true); view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true); view.setUint16(34, 16, true); writeString(36, 'data'); view.setUint32(40, dataBytes, true);
  for (let i = 0; i < samples.length; i++) {
    const sample = Math.max(-1, Math.min(1, Number(samples[i]) || 0));
    view.setInt16(44 + i * 2, sample < 0 ? sample * 32768 : sample * 32767, true);
  }
  return new Blob([buffer], {type:'audio/wav'});
}
function resampleVoiceLinear(samples, sourceRate, targetRate) {
  const length = Math.max(1, Math.round(samples.length * targetRate / sourceRate));
  const result = new Float32Array(length), ratio = sourceRate / targetRate;
  for (let i = 0; i < length; i++) {
    const at = i * ratio, left = Math.min(samples.length - 1, Math.floor(at));
    const right = Math.min(samples.length - 1, left + 1), mix = at - left;
    result[i] = samples[left] * (1 - mix) + samples[right] * mix;
  }
  return result;
}
async function recordedVoiceToWav(blob) {
  if (!blob?.size) throw new Error('Запись пуста.');
  const AudioContextClass = window.AudioContext || window.webkitAudioContext;
  if (!AudioContextClass) throw new Error('В этом окне недоступна локальная обработка аудио.');
  const context = new AudioContextClass();
  try {
    const decoded = await context.decodeAudioData(await blob.arrayBuffer());
    if (!decoded.length || !decoded.numberOfChannels) throw new Error('Не удалось прочитать аудиозапись.');
    const mono = new Float32Array(decoded.length), scale = 1 / decoded.numberOfChannels;
    for (let channel = 0; channel < decoded.numberOfChannels; channel++) {
      const source = decoded.getChannelData(channel);
      for (let i = 0; i < mono.length; i++) mono[i] += source[i] * scale;
    }
    if (mono.length > decoded.sampleRate * 120) throw new Error('Запись длиннее двух минут.');
    let samples = mono;
    if (decoded.sampleRate !== 16000) samples = resampleVoiceLinear(mono, decoded.sampleRate, 16000);
    const wav = writeVoiceWav16(samples, 16000);
    if (wav.size > 8 * 1024 * 1024) throw new Error('WAV-запись больше лимита 8 МБ.');
    return wav;
  } finally { try { await context.close(); } catch (_) { /* decoder cleanup */ } }
}
function voiceBufferToBase64(buffer) {
  const bytes = new Uint8Array(buffer); let binary = '';
  for (let start = 0; start < bytes.length; start += 0x8000)
    binary += String.fromCharCode(...bytes.subarray(start, Math.min(start + 0x8000, bytes.length)));
  return btoa(binary);
}
function closeLiveVoiceStream() {
  if (liveVoiceMaxTimer) { clearTimeout(liveVoiceMaxTimer); liveVoiceMaxTimer = null; }
  if (liveVoiceStream) { for (const track of liveVoiceStream.getTracks()) track.stop(); liveVoiceStream = null; }
}
function abortLiveVoiceRecording(message) {
  const recorder = liveVoiceRecorder;
  liveVoiceRecorder = null; liveVoiceRecording = false; liveVoiceStopping = false; liveVoiceBusy = false; liveVoiceChunks = [];
  if (recorder) { recorder.ondataavailable = null; recorder.onstop = null; try { if (recorder.state !== 'inactive') recorder.stop(); } catch (_) { /* already stopped */ } }
  closeLiveVoiceStream();
  setLiveVoiceStatus('live-voice-record-status', message, true); syncLiveVoiceUi();
}
function stopLiveVoiceRecording() {
  if (!liveVoiceRecorder || liveVoiceStopping || liveVoiceRecorder.state === 'inactive') return;
  liveVoiceStopping = true; setLiveVoiceStatus('live-voice-record-status', 'Завершаю запись…'); syncLiveVoiceUi();
  try { liveVoiceRecorder.stop(); }
  catch (error) { abortLiveVoiceRecording(error?.message || 'Не удалось остановить запись.'); }
}
async function processLiveVoiceRecording(blob) {
  try {
    setLiveVoiceStatus('live-voice-record-status', 'Локально преобразую запись в WAV и отправляю её только в KoboldCpp…');
    const wav = await recordedVoiceToWav(blob);
    const result = await transcribeLiveVoice(voiceBufferToBase64(await wav.arrayBuffer()));
    if (typeof result.text !== 'string') throw new Error('Локальный KoboldCpp не вернул текст распознавания.');
    liveVoiceTranscript = result.text.trim().slice(0, 8000);
    const transcript = document.getElementById('live-voice-transcript');
    if (transcript?.isConnected) transcript.value = liveVoiceTranscript;
    setLiveVoiceStatus('live-voice-record-status', liveVoiceTranscript
      ? 'Распознано локально. Проверьте текст; в чат он попадёт только после отдельного нажатия.'
      : 'Речь не распознана; запись не добавлена в чат.');
  } catch (error) {
    setLiveVoiceStatus('live-voice-record-status', error?.message || 'Не удалось локально распознать запись.', true);
  } finally { liveVoiceBusy = false; syncLiveVoiceUi(); }
}
async function startLiveVoiceRecording() {
  if (!liveVoiceCapabilities?.ready || liveVoiceCapabilities.transcribe === false) {
    setLiveVoiceStatus('live-voice-record-status', 'Распознавание недоступно на текущем локальном сервере.', true); return;
  }
  if (liveVoiceIsChatBusy() || liveVoiceBusy) {
    setLiveVoiceStatus('live-voice-record-status', 'Дождитесь завершения чата, перевода или другой голосовой операции.', true); return;
  }
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    setLiveVoiceStatus('live-voice-record-status', 'В этом окне нет поддержки MediaRecorder/getUserMedia. Проверьте актуальный WebView2.', true); return;
  }
  liveVoiceBusy = true; syncLiveVoiceUi();
  try {
    liveVoiceStream = await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true}});
    liveVoiceBusy = false;
    const candidates = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4'];
    const mimeType = candidates.find(value => window.MediaRecorder.isTypeSupported?.(value)) || '';
    liveVoiceRecorder = new window.MediaRecorder(liveVoiceStream, mimeType ? {mimeType} : {});
    liveVoiceChunks = []; liveVoiceStopping = false; liveVoiceRecording = true;
    liveVoiceRecorder.ondataavailable = event => { if (event.data?.size) liveVoiceChunks.push(event.data); };
    liveVoiceRecorder.onerror = () => abortLiveVoiceRecording('Ошибка записи микрофона.');
    liveVoiceRecorder.onstop = () => {
      const recorder = liveVoiceRecorder;
      const blob = new Blob(liveVoiceChunks, {type:recorder?.mimeType || liveVoiceChunks[0]?.type || 'audio/webm'});
      liveVoiceChunks = []; liveVoiceRecorder = null; liveVoiceRecording = false; liveVoiceStopping = false;
      closeLiveVoiceStream(); liveVoiceBusy = true; syncLiveVoiceUi(); void processLiveVoiceRecording(blob);
    };
    liveVoiceRecorder.start(250);
    setLiveVoiceStatus('live-voice-record-status', 'Запись… остановите, когда закончите. Запись остаётся в памяти этого окна.');
    syncLiveVoiceUi();
    liveVoiceMaxTimer = setTimeout(() => { if (liveVoiceRecording) { setLiveVoiceStatus('live-voice-record-status', 'Достигнут лимит 2 минуты; распознаю…'); stopLiveVoiceRecording(); } }, 120000);
  } catch (error) {
    closeLiveVoiceStream(); liveVoiceRecorder = null; liveVoiceChunks = []; liveVoiceRecording = false; liveVoiceStopping = false; liveVoiceBusy = false;
    const denied = error?.name === 'NotAllowedError' || error?.name === 'PermissionDeniedError';
    setLiveVoiceStatus('live-voice-record-status', denied
      ? 'Нет разрешения на микрофон. Разрешите его для AI-lokai Desktop в настройках Windows/WebView2.'
      : error?.message || 'Не удалось открыть микрофон.', true);
    syncLiveVoiceUi();
  }
}
export function releaseLiveVoiceAudio() {
  const player = document.getElementById('live-voice-audio');
  if (player) { player.pause(); player.removeAttribute('src'); player.load(); player.hidden = true; }
  if (liveVoiceObjectUrl) { URL.revokeObjectURL(liveVoiceObjectUrl); liveVoiceObjectUrl = ''; }
}
function voicePlainText(source){
  let text=String(source||'').replace(/```[\s\S]*?```/g,' Кодовый блок пропущен. ').replace(/`([^`]+)`/g,'$1').replace(/!\[([^\]]*)\]\([^)]*\)/g,' ').replace(/\[([^\]]+)\]\([^)]*\)/g,'$1').replace(/^\s{0,3}#{1,6}\s*/gm,'').replace(/^\s*>+\s?/gm,'').replace(/^\s*[-+*]\s+/gm,'').replace(/^\s*\d+[.)]\s+/gm,'').replace(/[*_~]{1,3}/g,'').replace(/\|/g,' ').replace(/\n{3,}/g,'\n\n').trim();
  if(text.length>7900)text=text.slice(0,7800).replace(/\s+\S*$/,'')+' … Длинный ответ сокращён для озвучки.';return text
}
async function synthesizeLiveVoiceText(text) {
  const clean = voicePlainText(text);
  if (!clean) { setLiveVoiceStatus('live-voice-speech-status', 'Введите текст для озвучки.', true); return; }
  if (!liveVoiceCapabilities?.ready || liveVoiceCapabilities.tts === false) {
    setLiveVoiceStatus('live-voice-speech-status', 'Локальная модель озвучки недоступна.', true); return;
  }
  if (liveVoiceBusy || liveVoiceIsChatBusy()) {
    setLiveVoiceStatus('live-voice-speech-status', 'Дождитесь завершения чата или другой локальной операции.', true); return;
  }
  liveVoiceBusy = true; syncLiveVoiceUi(); releaseLiveVoiceAudio();
  setLiveVoiceStatus('live-voice-speech-status', 'Синтезирую аудио на локальном KoboldCpp…');
  try {
    const blob = await synthesizeLiveSpeech(clean, document.getElementById('live-voice-speaker')?.value || '');
    const player = document.getElementById('live-voice-audio');
    if (!player?.isConnected) return;
    liveVoiceObjectUrl = URL.createObjectURL(blob); player.src = liveVoiceObjectUrl; player.hidden = false; player.load();
    try { await player.play(); setLiveVoiceStatus('live-voice-speech-status', 'Аудио готово и озвучивается локально. Плеер ниже позволяет поставить на паузу или повторить.'); }
    catch (_) { setLiveVoiceStatus('live-voice-speech-status', 'Аудио готово локально. Нажмите ▶ в плеере, если воспроизведение не началось.'); }
  } catch (error) {
    setLiveVoiceStatus('live-voice-speech-status', error?.message || 'Не удалось синтезировать речь локально.', true);
  } finally { liveVoiceBusy = false; syncLiveVoiceUi(); }
}
function fillLiveVoiceWithLastAnswer() {
  const messages = liveTelemetry().snapshot?.state?.messages || [];
  const answer = [...messages].reverse().find(message => message?.role === 'assistant' && String(message.content || '').trim());
  if (!answer) { notice('В текущем чате пока нет ответа для озвучки.'); return; }
  const text = document.getElementById('live-voice-text');
  if (text) { text.value = voicePlainText(answer.content); text.focus(); syncLiveVoiceUi(); }
}
function useLiveVoiceTranscript() {
  const transcript = String(document.getElementById('live-voice-transcript')?.value || '').trim();
  if (!transcript || liveVoiceIsChatBusy()) return;
  liveVoiceTranscript = transcript;
  navigateToPage('chat');
  const prompt = document.getElementById('b1-prompt');
  if (!prompt) { notice('Не удалось открыть черновик чата. Текст распознавания сохранён на странице «Голос».'); return; }
  prompt.value = transcript; prompt.dispatchEvent(new Event('input', {bubbles:true})); prompt.focus();
  notice('Текст вставлен в черновик. Проверьте его и отправьте вручную.');
}

export function isLiveVoiceBusy() {
  return liveVoiceRecording || liveVoiceStopping || liveVoiceBusy;
}

export function bindLiveVoiceEvents(navigate) {
  if (!desktopLive || voiceEventsBound) return;
  navigateToPage = navigate;
  voiceEventsBound = true;

  document.addEventListener('click', async event => {
    const button = event.target.closest('#live-voice-record,#live-voice-refresh,#live-voice-use-transcript,#live-voice-last-answer');
    if (!button) return;
    if (button.id === 'live-voice-record') {
      if (liveVoiceRecording) stopLiveVoiceRecording();
      else await startLiveVoiceRecording();
      return;
    }
    if (button.id === 'live-voice-refresh') {
      button.disabled = true;
      try { await mountLiveVoice(); }
      finally { if (button.isConnected) button.disabled = false; }
      return;
    }
    if (button.id === 'live-voice-use-transcript') { useLiveVoiceTranscript(); return; }
    if (button.id === 'live-voice-last-answer') fillLiveVoiceWithLastAnswer();
  });

  document.addEventListener('change', event => {
    if (event.target.id !== 'live-voice-speaker') return;
    try { localStorage.setItem('ai-lokai-desktop-voice-speaker', event.target.value); } catch (_) { /* optional preference */ }
  });

  document.addEventListener('submit', async event => {
    if (event.target.id !== 'live-voice-tts') return;
    event.preventDefault();
    await synthesizeLiveVoiceText(String(event.target.elements.text.value || '').trim());
  });

  document.addEventListener('input', event => {
    if (event.target.id === 'live-voice-transcript') { liveVoiceTranscript = event.target.value; syncLiveVoiceUi(); }
    if (event.target.id === 'live-voice-text') syncLiveVoiceUi();
  });
}
