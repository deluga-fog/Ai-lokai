import { desktopLive, liveChatPage, mountLiveChat, newLiveChat, liveTelemetry, translateLive, setGenerationLimit, saveGenerationOptions, saveLocalConnection, refreshLocalProvider, saveSessionComponents, setDefaultLiveInteractionMode, resetResourceTimer, saveWorkspaceRoot, listLiveCapabilities, listLiveLocalModels, planLiveLocalModel, setLiveModelDirectory, getLiveModelServerStatus, startLiveLocalModel, stopLiveLocalModel, listLiveSessions, mutateLiveSession, listLiveProjects, mutateLiveProject, updatePermissionPolicy, listLiveSkills, getLiveSkillDocument, listLiveWorkspaceFiles, readLiveWorkspaceFile, stopLiveTurn, getLiveVoiceStatus, transcribeLiveVoice, synthesizeLiveSpeech, getLiveContext, compactLiveContext, getLiveSearchDiagnostics, getLiveBlenderStatus, setLiveBlenderExecutable, startLiveBlenderAction, stopLiveBlenderAction, getLiveDictionaryStatus, installLiveDictionary, setLiveDictionaryEnabled, uninstallLiveDictionary, lookupLiveDictionary } from "./services/desktop-live.js";
import {
  state,
  defaults,
  saveSettings,
  applySettings,
  clamp,
  saveDemoModules,
  loadDemoModules,
  resetDemoModules,
} from "./state/store.js";
import { shell } from "./components/layout.js";
import { workPanel } from "./components/work-panel.js";
import { chatPage } from "./pages/chat.js";
import { sectionPage, titleFor } from "./pages/sections.js";
import { wizard, wizardCount } from "./components/wizard.js";
import {
  profiles,
  modules,
  moduleStates,
  demoProjects,
} from "./services/modules-demo.js";
import { demoMessages, demoFiles } from "./services/demo-data.js";
import {
  closeModal,
  modal,
  notice,
  escapeHtml,
  renderMessageText,
  numberSetting,
} from "./components/ui.js";

if (!desktopLive) {
  loadDemoModules();
  state.messages = structuredClone(demoMessages);
}
applySettings();
const app = document.getElementById("app");
let workspaceFileCache = new Map();
let workspaceFileListRequest = 0;
let workspaceFilePreviewRequest = 0;
let translatorDraftText = '', translatorDraftContext = '', translatorResult = '', translatorMessage = '', translationInFlight = false;
let liveVoiceCapabilities = null, liveVoiceRecorder = null, liveVoiceStream = null, liveVoiceChunks = [];
let liveVoiceRecording = false, liveVoiceStopping = false, liveVoiceBusy = false, liveVoiceMaxTimer = null;
let liveVoiceObjectUrl = '', liveVoiceTranscript = '';
let liveDictionaryStatus = null, dictionaryMountRequest = 0, dictionaryConsent = false;
let dictionaryActionBusy = false, dictionaryUiMessage = '', dictionarySelection = '';
let dictionaryMenu = null, dictionaryDialog = null, dictionaryReturnFocus = null;

function renderShell() {
  app.innerHTML = shell();
  const panelToggle = app.querySelector('.topbar [data-action="toggle-right"]');
  panelToggle?.setAttribute('aria-label', state.settings.rightOpen ? 'Закрыть данные чата' : 'Открыть данные чата');
  panelToggle?.setAttribute('aria-expanded', String(state.settings.rightOpen));
  if (desktopLive) {
    app.querySelector('.desktop-shell').classList.add('is-live');
    const version = document.querySelector('meta[name="app-version"]')?.content || 'Desktop';
    app.querySelector('.brand-version').textContent = `${version} · локально`;
    app.querySelector('.preview-badge').textContent = `${version} · ЛОКАЛЬНЫЙ ЧАТ`;
    document.title = `Ai-lokai Desktop · ${version}`;
    app.querySelector('.side-status strong').textContent = 'Локальное ядро';
    app.querySelector('.side-status small').textContent = 'Другие разделы — в разработке';
    app.querySelector('.footer-right').textContent = 'Локальное подключение';
    app.querySelector('.footer > span').textContent = 'Состояние модели проверяется при отправке';
  }
  renderContent();
  renderPanel();
  setupResizers();
}
function liveSettings() {
  const {snapshot, provider} = liveTelemetry();
  const c = snapshot?.state?.connection || {}, g = snapshot?.state?.generation_options || {};
  const number = (key, title, min, max, step, fallback, help) => numberSetting({key, title, min, max, step, fallback, help, value:g[key]});
  const tab = state.settings.settingsTab;
  const pane = id => `data-settings-pane="${id}" ${tab === id ? '' : 'hidden'}`;
  const tabs = [['interface','Интерфейс'],['connection','Подключение'],['generation','Генерация'],['telemetry','Телеметрия'],['workspace','Папки и права']];
  const models = [...new Set([c.model, ...(provider?.models || [])].filter(Boolean))];
  return `<section class="section-screen live-settings"><h1>Настройки</h1><div class="settings-tabs" role="tablist" aria-label="Разделы настроек">${tabs.map(([id,label]) => `<button type="button" role="tab" data-settings-tab="${id}" aria-selected="${tab === id}">${label}</button>`).join('')}</div><div class="settings-grid">
  <section class="settings-card" ${pane("interface")}><h2>Интерфейс</h2><p>Язык: русский. Другие языки и темы — в разработке.</p><form id="live-default-chat-mode"><label>Режим по умолчанию для новых чатов <select name="mode"><option value="Chat" ${(snapshot?.state?.default_interaction_mode || 'Chat') === 'Chat' ? 'selected' : ''}>Chat</option><option value="Agent" ${(snapshot?.state?.default_interaction_mode || 'Chat') === 'Agent' ? 'selected' : ''}>Agent</option></select></label><button type="submit">Сохранить режим по умолчанию</button><small>Существующие чаты не меняются.</small></form><label>Масштаб <output id="scale-value">${state.settings.scale}%</output><input type="range" data-setting="scale" min="80" max="150" step="5" value="${state.settings.scale}"></label><label>Размер текста <output id="textSize-value">${state.settings.textSize} px</output><input type="range" data-setting="textSize" min="14" max="24" value="${state.settings.textSize}"></label><label><input type="checkbox" data-setting="enterSends" ${state.settings.enterSends ? 'checked' : ''}> Enter отправляет, Shift+Enter — новая строка</label><p>Если выключено: Ctrl+Enter отправляет.</p></section>
  <section class="settings-card" ${pane("connection")}><h2>Подключение</h2><p>Провайдер: локальный KoboldCpp. Проверяется сохранённый адрес.</p><form id="live-connection"><label>Адрес API <input name="base_url" required value="${escapeHtml(c.base_url || '')}"></label><label>Идентификатор модели для запроса <select name="model" required>${models.map(x=>`<option value="${escapeHtml(x)}" ${x === c.model ? 'selected' : ''}>${escapeHtml(x)}</option>`).join('')}</select></label><button type="submit">Сохранить</button> <button type="button" id="live-refresh">Проверить и обновить модели</button></form><p id="live-provider-status">${provider?.ready ? `Сервер отвечает. Первое сообщённое имя: ${escapeHtml(provider.model_id || 'не сообщено')}. KoboldCpp использует загруженную на сервере модель.` : 'Сервер недоступен или проверяется'}</p></section>
  <section class="settings-card" ${pane("generation")}><h2>Генерация</h2><p>Пустое поле — параметр сервера. Поддержка значений зависит от KoboldCpp.</p><form id="live-generation">${number('max_tokens','Максимум токенов',1,131072,1,1024,'Верхний предел токенов ответа; пустое поле оставляет решение серверу.')} ${number('temperature','Temperature',0,2,0.01,0.3,'Регулирует случайность выбора токенов.')} ${number('top_p','Top-p',0.001,1,0.001,0.9,'Ограничивает выбор по суммарной вероятности.')} ${number('top_k','Top-k',0,1000,1,40,'Ограничивает число кандидатов; ноль зависит от сервера.')} ${number('repetition_penalty','Repeat penalty',0.5,2,0.01,1.1,'Меняет штраф за повторение токенов; поддержка зависит от сервера.')}<label><input name="stream" type="checkbox" ${g.stream !== false ? 'checked' : ''}> Потоковая генерация</label><button type="submit">Сохранить</button></form><form id="b2-limit"><label for="b2-limit-value">Жёсткий лимит ответа ядра (токены)</label><input id="b2-limit-value" type="number" min="1" max="131072" placeholder="Не задано" value="${snapshot?.state?.generation_limit ?? ''}"><button type="submit">Сохранить лимит ответа</button><p class="muted">Пустое поле снимает лимит ядра; серверный предел остаётся неизвестным. Это ограничение не меняет контекст KoboldCpp.</p></form></section>
  <section class="settings-card" ${pane("telemetry")}><h2>Телеметрия</h2><label><input type="checkbox" data-setting="footerVisible" ${state.settings.footerVisible ? 'checked' : ''}> Показывать нижнюю строку</label><label>Обновление экрана <select data-setting="resourceInterval">${[1,2,5,10].map(v=>`<option value="${v}" ${Number(state.settings.resourceInterval) === v ? 'selected' : ''}>${v} с</option>`).join('')}</select></label><p>Сбор выполняется раз в секунду, настройка меняет частоту отображения.</p>${Object.entries({cpu:'CPU',ram:'RAM',gpu:'GPU',vram:'VRAM',shared:'Shared GPU',temp:'Температура',compute:'Compute',power:'Мощность GPU',app:'Процесс Ai-lokai',speed:'Скорость генерации'}).map(([k,label])=>`<label><input type="checkbox" data-metric="${k}" ${state.settings.resourceMetrics[k] ? 'checked' : ''}> ${label}</label>`).join('')}</section>
  <section class="settings-card" ${pane("workspace")}><h2>Рабочая папка и инструменты</h2><p>Текущая папка: ${escapeHtml(snapshot?.state?.workspace_dir || 'неизвестна')}</p><p>Для новых чатов создаётся отдельная подпапка с ID. Существующие чаты и файлы не перемещаются. В указанной папке агент может автоматически выполнять некоторые операции; это не песочница ОС.</p><form id="live-workspace"><label>Корень рабочих папок для новых чатов <input name="root" value="${escapeHtml(snapshot?.state?.default_workspace_root || '')}" placeholder="Абсолютный путь к существующей папке"></label><button type="submit">Сохранить папку</button><button type="button" id="live-workspace-default">Использовать папку данных</button></form><p>Для текущего чата можно ограничить компоненты; включение не отменяет общих правил и подтверждений.</p><form id="live-components">${Object.entries({coding:'Код и файловые инструменты',web:'Интернет',vision:'Изображения',blender:'Blender'}).map(([key,label])=>`<label><input name="${key}" type="checkbox" ${!(snapshot?.state?.disabled_components || []).includes(key) ? 'checked' : ''}> ${label}</label>`).join('')}<button type="submit">Сохранить для чата</button></form><p>Дополнительно отключено политикой: ${escapeHtml((snapshot?.state?.effective_disabled_components || []).join(', ') || 'нет')}</p><pre>${escapeHtml(snapshot?.state?.permission_summary || '')}</pre><h3>Постоянные правила ядра · установка</h3><p>Сохраняются глобально для приложения. Проверка ядра: deny → ask → allow; системные запреты и разовые подтверждения имеют приоритет. Здесь можно только добавлять ограничения ask/deny и отзывать allow; удалять deny/ask или добавлять новые разрешения Desktop не позволяет.</p><form id="live-permission-restrict"><label>Действие <select name="effect"><option value="ask">Спрашивать каждый раз</option><option value="deny">Запретить</option></select></label><label>Класс команды <select name="rule">${[['read','Чтение'],['check','Проверка'],['write','Запись'],['net','Сеть'],['exec','Выполнение кода'],['delete','Удаление'],['danger','Опасные команды']].map(([id,label])=>`<option value="class:${id}">${label}</option>`).join('')}</select></label><button type="submit">Добавить ограничение</button></form><p id="live-permission-status" role="status"></p>${['deny','ask','allow'].map(k=>`<p><strong>${k === 'deny' ? 'Запреты' : k === 'ask' ? 'Всегда спрашивать' : 'Постоянно разрешено'}:</strong></p><ul class="live-policy-list">${(snapshot?.state?.permission_policy?.[k] || []).map(rule=>`<li><code>${escapeHtml(rule)}</code>${k === 'allow' ? ` <button type="button" data-permission-revoke="${escapeHtml(rule)}">Отозвать разрешение</button>` : ''}</li>`).join('') || '<li>нет</li>'}</ul>`).join('')}<p>Постоянные запреты, заданные защитой ядра, нельзя переопределить или удалить отсюда. Редактирование разрешённых Bash-шаблонов выполняется только отзывом точного сохранённого правила.</p></section></div></section>`;
}
const projectComponents = {coding:'Код и файлы', web:'Интернет', vision:'Изображения', blender:'Blender'};
function liveCostPage() {
  const {provider, snapshot} = liveTelemetry();
  const messages = snapshot?.state?.messages || [];
  const assistant = messages.filter(message => message?.role === 'assistant');
  const usageRows = assistant.map(message => message?.details?.usage || {}).filter(usage =>
    ['prompt_tokens','completion_tokens','total_tokens','reasoning_tokens'].some(key => Number.isSafeInteger(usage[key]) && usage[key] >= 0));
  const known = key => usageRows.some(usage => Number.isSafeInteger(usage[key]) && usage[key] >= 0);
  const total = key => {
    let sum = 0;
    for (const usage of usageRows) if (Number.isSafeInteger(usage[key]) && usage[key] >= 0) {
      sum += usage[key]; if (!Number.isSafeInteger(sum)) return null;
    }
    return sum;
  };
  const show = key => !known(key) ? 'Не передано' : total(key) === null ? 'Сумма слишком велика для точного счёта' : String(total(key));
  return `<section class="section-screen live-cost"><h1>Использование и расходы</h1><p>Сводка только по текущему чату и только по точным счётчикам, переданным провайдером. Другие чаты не перечитываются.</p><section class="settings-card"><h2>Провайдер: ${escapeHtml(provider?.model_id || snapshot?.state?.connection?.model || 'локальный KoboldCpp')}</h2><p>Ответов с данными usage: ${usageRows.length} из ${assistant.length}. Старые ходы без точных счётчиков и ответы без usage не оцениваются.</p><dl class="live-cost-grid"><dt>Промпт-токены</dt><dd id="live-cost-prompt">${show('prompt_tokens')}</dd><dt>Токены ответа</dt><dd id="live-cost-completion">${show('completion_tokens')}</dd><dt>Всего токенов</dt><dd id="live-cost-total">${show('total_tokens')}</dd><dt>Reasoning tokens</dt><dd id="live-cost-reasoning">${show('reasoning_tokens')}</dd></dl><p><strong>Денежная стоимость: не рассчитана.</strong> Локальный KoboldCpp не сообщает тарифы или цену; стоимость не считается нулевой. Облачные вызовы и интеграция <code>arena_ledger.py</code> в Desktop не включены.</p></section></section>`;
}
function liveTranslatorPage() {
  return `<section class="section-screen live-translator"><h1>Переводчик</h1><p>English → русский · офлайн через текущий локальный KoboldCpp. Текст и контекст передаются только локальной модели; перевод не добавляется в историю чата и не использует инструменты.</p><section class="settings-card"><p id="live-translate-model" role="status">Проверка локальной модели…</p><form id="live-translator"><label>Английское слово, фраза или текст<textarea id="live-translate-text" name="text" rows="6" maxlength="8000" placeholder="Например: I’m feeling blue today.">${escapeHtml(translatorDraftText)}</textarea><small>До 8 000 символов. Для длинного текста сервер применит свой предел.</small></label><label>Контекст (необязательно)<textarea id="live-translate-context" name="context" rows="3" maxlength="4000" placeholder="Предложение или ситуация, где встретилось слово">${escapeHtml(translatorDraftContext)}</textarea></label><p>Нажмите Ctrl+Enter для перевода. Контекст помогает выбрать значение многозначных слов.</p><div class="live-translate-actions"><button type="submit" id="live-translate-submit">Перевести локально</button><button type="button" id="live-translate-clear">Очистить</button></div><p id="live-translate-status" role="status" aria-live="polite"></p></form><section id="live-translate-result-wrap" ${translatorResult ? '' : 'hidden'}><div class="live-translate-result-head"><h2>Перевод</h2><button type="button" id="live-translate-copy">Копировать</button></div><pre id="live-translate-result"></pre></section></section><p>Одновременно выполняется только одно действие с локальной моделью. Облачные API не вызываются.</p></section>`;
}
function liveVoicePage() {
  return `<section class="section-screen live-voice"><h1>Голос</h1>
    <p>Локальное распознавание и озвучка через текущий KoboldCpp. Запись с микрофона отправляется только на loopback API этого компьютера. Операции не добавляются в историю чата без отдельного действия.</p>
    <section class="settings-card"><h2>Возможности локального сервера</h2><p id="live-voice-capability-status" role="status" aria-live="polite">Проверка локальных голосовых моделей…</p><p id="live-voice-capability-detail"></p><button type="button" id="live-voice-refresh">Проверить снова</button></section>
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
function syncLiveTranslatorUi() {
  const form = document.getElementById('live-translator');
  if (!form) return;
  const {provider, snapshot, translationPending} = liveTelemetry();
  const busy = Boolean(snapshot?.active || snapshot?.state?.busy || snapshot?.state?.translation_busy || snapshot?.state?.voice_busy);
  const inFlight = translationInFlight || translationPending || Boolean(snapshot?.state?.translation_busy);
  const ready = provider?.ready === true;
  const text = form.elements.text;
  const context = form.elements.context;
  const submit = document.getElementById('live-translate-submit');
  const clear = document.getElementById('live-translate-clear');
  const status = document.getElementById('live-translate-status');
  const resultWrap = document.getElementById('live-translate-result-wrap');
  const result = document.getElementById('live-translate-result');
  document.getElementById('live-translate-model').textContent = ready
    ? `Локальная модель готова: ${provider.model_id || 'имя не сообщено'}`
    : 'Нужен готовый локальный KoboldCpp; перевод не отправляется в облако.';
  text.disabled = inFlight; context.disabled = inFlight;
  submit.disabled = !ready || busy || inFlight || !text.value.trim();
  clear.disabled = inFlight;
  if (status) status.textContent = inFlight ? 'Перевожу локальной моделью…'
    : busy ? 'Локальная модель занята чатом или другой операцией; попробуйте после завершения.'
    : !ready ? 'Для перевода нужна готовая локальная модель KoboldCpp.'
    : translatorMessage || 'Офлайн: отправляется только текст и контекст этого поля.';
  if (result && result.textContent !== translatorResult) result.textContent = translatorResult;
  if (resultWrap) resultWrap.hidden = !translatorResult;
}
function liveVoiceIsChatBusy() {
  const snapshot = liveTelemetry().snapshot;
  return Boolean(snapshot?.active || snapshot?.state?.busy || snapshot?.state?.translation_busy || snapshot?.state?.voice_busy);
}
function syncLiveVoiceUi() {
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
async function mountLiveVoice() {
  const status = document.getElementById('live-voice-capability-status');
  if (!status) return;
  status.textContent = 'Проверяю только loopback API текущего KoboldCpp…';
  try {
    const caps = await getLiveVoiceStatus();
    if (!status.isConnected) return;
    liveVoiceCapabilities = caps;
    status.textContent = caps.message || (caps.ready ? 'Локальный статус получен.' : 'Голосовые функции недоступны.');
    const supported = value => value === true ? 'доступно' : value === false ? 'не загружено' : 'проверяется при запросе';
    const detail = document.getElementById('live-voice-capability-detail');
    if (detail) detail.textContent = `Распознавание: ${supported(caps.transcribe)} · озвучка: ${supported(caps.tts)}${caps.version ? ` · KoboldCpp ${caps.version}` : ''}`;
    updateLiveVoiceSpeakers(caps.voices || []);
  } catch (error) {
    liveVoiceCapabilities = null;
    if (status.isConnected) status.textContent = error?.message || 'Не удалось проверить локальный голосовой API.';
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
      ? 'Нет разрешения на микрофон. Разрешите его для Ai-lokai Desktop в настройках Windows/WebView2.'
      : error?.message || 'Не удалось открыть микрофон.', true);
    syncLiveVoiceUi();
  }
}
function releaseLiveVoiceAudio() {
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
  navigate('chat');
  const prompt = document.getElementById('b1-prompt');
  if (!prompt) { notice('Не удалось открыть черновик чата. Текст распознавания сохранён на странице «Голос».'); return; }
  prompt.value = transcript; prompt.dispatchEvent(new Event('input', {bubbles:true})); prompt.focus();
  notice('Текст вставлен в черновик. Проверьте его и отправьте вручную.');
}
function liveLocalModelsPage() {
  const {provider, snapshot, contextSize} = liveTelemetry();
  const models = [...new Set([snapshot?.state?.connection?.model, ...(provider?.models || [])].filter(Boolean))];
  return `<section class="section-screen live-local"><h1>Локальные модели</h1>
    <section class="settings-card"><h2>Подключённый сервер</h2>
      <p>${provider?.ready ? 'Сервер отвечает' : 'Сервер не готов или недоступен'}</p>
      <p>Модель, сообщённая сервером: ${escapeHtml(provider?.model_id || 'не сообщена')}</p>
      <p>Идентификатор в запросах: ${escapeHtml(snapshot?.state?.connection?.model || 'не задан')}</p>
      <p>Серверный предел контекста: ${escapeHtml(contextSize ?? 'не сообщён')}</p>
      <p>Подключённый сервер отображается отдельно от выбранного GGUF. Если он внешний, Desktop не меняет его модель и не останавливает процесс.</p>
      <ul>${models.map(model => `<li>${escapeHtml(model)}</li>`).join('') || '<li>Список не сообщён.</li>'}</ul>
      <button type="button" id="live-local-refresh">Проверить подключение</button> <button type="button" data-page="settings">Настроить адрес</button>
    </section>
    <section class="settings-card" id="live-local-catalog"><h2>Каталог GGUF и запуск модели</h2>
      <p>Каталог читает верхний уровень выбранной папки без копирования файлов. Выберите существующую папку через Проводник или введите её абсолютный путь. Ни Blender, ни KoboldCpp, ни модели не скачиваются или не устанавливаются приложением.</p>
      <form id="live-local-directory-form">
        <label for="live-local-model-directory">Папка с GGUF</label>
        <input id="live-local-model-directory" name="path" type="text" maxlength="2048" autocomplete="off" placeholder="Абсолютный путь к существующей папке" required>
        <div class="live-local-directory-actions"><button type="button" id="live-local-directory-browse">Выбрать папку…</button><button type="submit" id="live-local-directory-save">Сохранить и просканировать</button></div>
      </form>
      <p id="live-local-directory-note" role="status">Папка доступна только для чтения; выбор не перемещает и не меняет файлы.</p>
      <p id="live-local-catalog-status" role="status" aria-live="polite">Сканирование каталога…</p>
      <button type="button" id="live-local-catalog-refresh">Обновить каталог</button>
      <form id="live-local-plan-form">
        <label for="live-local-model-select">GGUF-модель</label>
        <select id="live-local-model-select" name="model" required disabled><option value="">Нет моделей</option></select>
        <label for="live-local-context">Контекст (токены)</label>
        <input id="live-local-context" name="context_tokens" type="number" min="512" max="32768" step="256" value="8192" required disabled>
        <button type="button" id="live-local-plan-submit" disabled>Рассчитать авторазмещение памяти</button>
        <details class="local-model-options" open><summary>Параметры явного запуска</summary>
          <label for="live-local-gpu-backend">Backend</label>
          <select id="live-local-gpu-backend" name="gpu_backend"><option value="auto">Авто (как legacy picker)</option><option value="cuda">CUDA</option><option value="vulkan">Vulkan</option><option value="cpu">Только CPU</option></select>
          <label class="local-model-check"><input id="live-local-gpu-auto" name="gpu_auto" type="checkbox" checked> Автоматически рассчитать GPU offload по доступной памяти</label>
          <label for="live-local-gpu-layers">GPU-слои (если авто выключено; 0–99)</label>
          <input id="live-local-gpu-layers" name="gpu_layers" type="number" min="0" max="99" step="1" value="0" disabled>
          <label for="live-local-threads">Потоки CPU (1–256)</label><input id="live-local-threads" name="threads" type="number" min="1" max="256" value="4">
          <label for="live-local-batch">Размер batch (8–8192)</label><input id="live-local-batch" name="batch_size" type="number" min="8" max="8192" value="512">
          <label for="live-local-kv">Квантизация KV</label><select id="live-local-kv" name="kv_quant"><option value="0">F16 (0)</option><option value="1" selected>Q8 (1)</option><option value="2">Q4 (2)</option></select>
          <label for="live-local-smartcache">SmartCache slots (0–8)</label><input id="live-local-smartcache" name="smartcache_slots" type="number" min="0" max="8" value="2">
          <label class="local-model-check"><input id="live-local-flash" name="flash_attention" type="checkbox" checked> Flash Attention</label>
          <label class="local-model-check"><input id="live-local-mmproj" name="mmproj_enabled" type="checkbox" checked> Подключить найденный парный mmproj, если он есть</label>
          <label for="live-local-jinja">Jinja template</label><select id="live-local-jinja" name="jinja_mode"><option value="auto">Авто по имени модели</option><option value="on">Включить</option><option value="off">Выключить</option></select>
          <label for="live-local-executable">Путь к уже установленному KoboldCpp.exe (необязательно)</label><input id="live-local-executable" name="executable_path" type="text" maxlength="2048" autocomplete="off" placeholder="Абсолютный путь к установленному файлу">
        </details>
        <button type="submit" id="live-local-start-submit" disabled>Явно запустить выбранную модель</button>
      </form>
      <div id="live-local-model-details"></div>
      <div id="live-local-plan-result" role="status" aria-live="polite"></div>
      <section class="local-model-server" aria-live="polite"><h3>Жизненный цикл KoboldCpp</h3><p id="live-local-server-status">Проверка локального сервера…</p><button type="button" id="live-local-server-refresh">Обновить статус</button> <button type="button" id="live-local-server-stop" disabled>Остановить только экземпляр Ai-lokai</button></section>
      <p class="local-models-caveat">Авторасчёт памяти остаётся доступен и применяется при запуске, если включён авто-offload. Запуск — только по явному нажатию, при свободном локальном порту и найденном KoboldCpp.exe. Если сервер уже отвечает или порт занят, второй экземпляр не запускается. Остановить можно только прямой дочерний процесс, для которого текущий Desktop удерживает Popen handle; имя процесса, PID-файл или внешний KoboldCpp для остановки не используются. При закрытии Desktop завершается только такой собственный процесс. Оценка GGUF не доказывает полноту весов, совместимость mmproj, наличие GPU или успешную загрузку.</p>
    </section>
  </section>`;
}
function liveBlenderPage() {
  const {snapshot} = liveTelemetry();
  const sessionId = snapshot?.state?.session_id || '';
  return `<section class="section-screen live-blender">
    <h1>Blender · текущий чат</h1>
    <p>Desktop использует только путь к уже установленному <code>blender.exe</code>; он не скачивает Blender. Выбор пути сам по себе не запускает программу. Каждая операция, включая просмотр версий и отмену задачи, требует отдельного подтверждения.</p>
    <section class="settings-card">
      <h2>Выбор исполняемого файла</h2>
      <p>Путь хранится в настройках Desktop, а не в проекте. Проверяется обычный файл с именем <code>blender.exe</code>; версия и совместимость не проверяются до запуска.</p>
      <form id="live-blender-executable-form">
        <label for="live-blender-executable">Абсолютный путь</label>
        <input id="live-blender-executable" name="path" type="text" maxlength="4000" autocomplete="off" placeholder="Абсолютный путь к уже установленному blender.exe">
        <div class="live-blender-actions"><button type="button" id="live-blender-executable-browse">Выбрать файл…</button><button type="submit" id="live-blender-executable-save">Сохранить путь</button><button type="button" id="live-blender-executable-clear">Сбросить путь</button></div>
      </form>
      <p id="live-blender-status" role="status" aria-live="polite">Чтение состояния…</p>
      <button type="button" id="live-blender-refresh">Обновить статус</button>
      <p id="live-blender-session">Текущий чат: ${escapeHtml(sessionId || 'загрузка…')}</p>
    </section>
    <section class="settings-card">
      <h2>Подтверждаемая операция</h2>
      <form id="live-blender-action-form">
        <label for="live-blender-action">Операция</label>
        <select id="live-blender-action" name="action">
          <option value="inspect">Данные сцены без рендера</option>
          <option value="render">Создать рендер-атлас</option>
          <option value="python">Выполнить Blender Python API</option>
          <option value="snapshot">Сохранить копию .blend</option>
          <option value="snapshot_packed">Упаковать ресурсы и сохранить копию</option>
          <option value="restore">Восстановить версию в новую копию</option>
          <option value="versions">Показать версии этого чата</option>
        </select>
        <label class="live-blender-field" data-blender-blend-field>Файл .blend (относительный путь от папки чата или абсолютный путь)
          <input id="live-blender-blend" name="blend" type="text" maxlength="4000" autocomplete="off" placeholder="scene.blend">
        </label>
        <p id="live-blender-blend-help" hidden>Для Python API поле можно оставить пустым: тогда будет создана новая пустая сцена.</p>
        <label class="live-blender-field" data-blender-python-field hidden>Python-код Blender (до 12 000 символов)
          <textarea id="live-blender-code" name="code" rows="8" maxlength="12000" spellcheck="false" placeholder="print(bpy.data.filepath)"></textarea>
        </label>
        <div class="live-blender-field" data-blender-render-field hidden>
          <label for="live-blender-level">Уровень рендера</label>
          <select id="live-blender-level" name="level"><option value="solid">Solid</option><option value="eevee">Eevee</option><option value="cycles">Cycles</option></select>
          <label for="live-blender-views">Ракурсы, через запятую</label>
          <input id="live-blender-views" name="views" type="text" maxlength="300" value="front,back,left,right,top">
        </div>
        <label class="live-blender-field" data-blender-version-field hidden>ID версии из списка этого чата
          <input id="live-blender-version" name="version" type="text" maxlength="32" autocomplete="off" placeholder="32 шестнадцатеричных символа">
        </label>
        <button type="submit" id="live-blender-prepare" disabled>Проверить детали и запросить подтверждение</button>
      </form>
      <p>Выполнение запускается только из подтверждения ниже. Код Blender — не песочница ОС: он может читать и менять файлы вне папки чата. Даже обычные действия с абсолютным путём могут затронуть внешние файлы.</p>
    </section>
    <section class="settings-card">
      <h2>Задача текущего чата</h2>
      <p id="live-blender-job" role="status" aria-live="polite">Активной задачи нет или статус загружается.</p>
      <button type="button" id="live-blender-stop" disabled>Подтвердить остановку</button>
      <pre id="live-blender-result" hidden></pre>
    </section>
    <dialog class="b1-live-dialog" id="live-blender-confirm">
      <h2 id="live-blender-confirm-title">Подтвердите операцию Blender</h2>
      <p>Проверьте точные параметры. Ничего не будет запущено, пока вы не отметите подтверждение и не нажмёте кнопку.</p>
      <pre id="live-blender-confirm-details" class="b1-live-pre"></pre>
      <label class="live-blender-ack"><input type="checkbox" id="live-blender-confirm-ack"> Я проверил детали и отдельно разрешаю это действие для указанного чата.</label>
      <div class="live-blender-actions"><button type="button" id="live-blender-confirm-cancel">Не выполнять</button><button type="button" id="live-blender-confirm-accept" disabled>Подтвердить и выполнить</button></div>
    </dialog>
  </section>`;
}
function formatLocalGiB(value) {
  if (value === null || value === undefined || value === '') return 'не измерено';
  return Number.isFinite(Number(value)) ? `${Number(value).toFixed(2)} ГиБ` : 'не измерено';
}
let modelServerPollTimer = null;
async function refreshLocalModelServerStatus() {
  const target = document.getElementById('live-local-server-status');
  if (!target?.isConnected) return;
  if (modelServerPollTimer) { clearTimeout(modelServerPollTimer); modelServerPollTimer = null; }
  try {
    const status = await getLiveModelServerStatus();
    if (!target.isConnected) return;
    if (!status.ok) throw new Error(status.error?.message || 'Статус сервера недоступен.');
    window.currentLocalModelServerStatus = status;
    target.textContent = status.message || status.state || 'Состояние неизвестно.';
    const stop = document.getElementById('live-local-server-stop');
    if (stop) stop.disabled = !status.can_stop;
    const start = document.getElementById('live-local-start-submit');
    const model = document.getElementById('live-local-model-select')?.value;
    const exe = document.getElementById('live-local-executable')?.value.trim();
    if (start) start.disabled = !(model && status.state === 'stopped' && (status.executable_available || exe));
    if (status.connection_updated) await refreshLocalProvider();
    if (status.state === 'starting' && target.isConnected)
      modelServerPollTimer = setTimeout(() => refreshLocalModelServerStatus(), 1500);
  } catch (error) {
    if (target.isConnected) target.textContent = error?.message || 'Не удалось проверить жизненный цикл локальной модели.';
  }
}
async function mountLiveLocalModels() {
  const root = document.getElementById('live-local-catalog');
  const status = document.getElementById('live-local-catalog-status');
  const select = document.getElementById('live-local-model-select');
  const context = document.getElementById('live-local-context');
  const planButton = document.getElementById('live-local-plan-submit');
  const details = document.getElementById('live-local-model-details');
  const result = document.getElementById('live-local-plan-result');
  const directoryInput = document.getElementById('live-local-model-directory');
  const contentScroller = document.getElementById('content');
  const scrollTop = contentScroller?.scrollTop || 0;
  const selectedBeforeRefresh = select?.value || '';
  if (!root || !status || !select || !context || !planButton || !details || !result) return;
  try {
    const catalog = await listLiveLocalModels();
    if (!root.isConnected) return;
    const models = catalog.models || [];
    if (directoryInput && catalog.models_directory) directoryInput.value = catalog.models_directory;
    select.innerHTML = '<option value="">Выберите модель…</option>' + models.map((model, index) =>
      `<option value="${escapeHtml(model.name)}" data-index="${index}" data-context="${Number(model.default_context_tokens) || 8192}">${escapeHtml(model.name)} · ${formatWorkspaceFileSize(model.size_bytes)}</option>`
    ).join('');
    select.disabled = !models.length;
    context.disabled = !models.length;
    planButton.disabled = !models.length;
    if (models.length) {
      const preferred = models.find(item => item.name === selectedBeforeRefresh)
        || models.find(item => item.name === catalog.last_selected_name) || models[0];
      select.value = preferred.name;
      context.value = String(preferred.default_context_tokens || 8192);
    }
    const launchForm = document.getElementById('live-local-plan-form');
    if (launchForm && !launchForm.dataset.savedOptionsLoaded) {
      const saved = catalog.launch_options || {};
      if (Number.isInteger(saved.context_tokens)) context.value = String(saved.context_tokens);
      if (saved.gpu_backend) launchForm.elements.gpu_backend.value = saved.gpu_backend;
      const autoLayers = document.getElementById('live-local-gpu-auto');
      const manualLayers = document.getElementById('live-local-gpu-layers');
      if (autoLayers) autoLayers.checked = saved.gpu_layers === undefined || saved.gpu_layers === 'auto';
      if (manualLayers) {
        manualLayers.value = String(Number.isInteger(saved.gpu_layers) ? saved.gpu_layers : Number.isInteger(saved.gpu_layers_resolved) ? saved.gpu_layers_resolved : 0);
        manualLayers.disabled = Boolean(autoLayers?.checked);
      }
      for (const [key, id] of [['threads','live-local-threads'],['batch_size','live-local-batch'],
                               ['kv_quant','live-local-kv'],['smartcache_slots','live-local-smartcache'],
                               ['jinja_mode','live-local-jinja'],['executable_path','live-local-executable']]) {
        const field = document.getElementById(id);
        if (field && saved[key] !== undefined) field.value = String(saved[key]);
      }
      const flash = document.getElementById('live-local-flash');
      const mmproj = document.getElementById('live-local-mmproj');
      if (flash && saved.flash_attention !== undefined) flash.checked = Boolean(saved.flash_attention);
      if (mmproj && saved.mmproj_enabled !== undefined) mmproj.checked = Boolean(saved.mmproj_enabled);
      launchForm.dataset.savedOptionsLoaded = '1';
    }
    const renderSelected = () => {
      const model = models.find(item => item.name === select.value);
      details.innerHTML = model ? `<p>${escapeHtml(model.description || '')}</p><p>GGUF v${Number(model.gguf_version)} · ${formatWorkspaceFileSize(model.size_bytes)} · метаданные ${model.metadata_supported ? 'поддерживаются планировщиком' : 'будут рассчитаны fallback-оценкой'} · контекст по умолчанию: ${Number(model.default_context_tokens) || 8192}</p><p>${model.has_matching_projector ? 'Найден файл mmproj с совпадающим именем; его фактическая совместимость отдельно не проверялась.' : 'Парный mmproj-файл не найден.'}</p>` : '';
      result.replaceChildren();
      const start = document.getElementById('live-local-start-submit');
      if (start && !select.value) start.disabled = true;
    };
    select.onchange = () => {
      const option = select.selectedOptions[0];
      context.value = option?.dataset.context || '8192';
      renderSelected();
      refreshLocalModelServerStatus();
    };
    renderSelected();
    const projectors = catalog.projectors || [];
    const ignored = catalog.ignored || [];
    const summary = catalog.directory_exists
      ? `${models.length} файлов-кандидатов с GGUF-заголовком · ${projectors.length} mmproj · просмотрено записей: ${catalog.scanned_entries}${catalog.truncated ? ' · список ограничен' : ''}`
      : 'Выбранная папка отсутствует; сканер ничего не создавал.';
    status.textContent = `${summary}${catalog.models_directory ? ` · ${catalog.models_directory}` : ''}`;
    if (catalog.directory_error) {
      status.textContent += ` · ${catalog.directory_error.diagnostic || 'Папка недоступна; проверьте разрешения и тип пути.'}`;
    }
    if (catalog.scan_error) {
      status.textContent += ` · Сканирование остановлено: ${catalog.scan_error.diagnostic || 'ошибка чтения папки.'}`;
    }
    if (!models.length) status.textContent += ' · подходящие GGUF не найдены.';
    if (catalog.ignored_count) {
      const labels = {empty:'пусто', invalid_header:'заголовок повреждён', unsupported_version:'версия GGUF 0',
        access_denied:'нет доступа', disappeared:'файл исчез', io_error:'ошибка чтения',
        not_regular:'не обычный файл', reparse_point:'ссылка/reparse point',
        identity_mismatch:'подмена пути', identity_unavailable:'ID недоступен',
        changed_during_scan:'изменился при проверке', unsafe_name:'небезопасное имя'};
      const summaryByReason = Object.entries(catalog.ignored_by_reason || {})
        .map(([reason, count]) => `${labels[reason] || reason}: ${Number(count)}`).join(', ');
      status.textContent += ` Исключено файлов: ${catalog.ignored_count}${summaryByReason ? ` (${summaryByReason})` : ''}.`;
      details.insertAdjacentHTML('beforeend', `<section class="local-models-ignored"><h4>Диагностика исключённых GGUF</h4><ul>${ignored.map(item => `<li><strong>${escapeHtml(item.name)}</strong> — ${escapeHtml(item.diagnostic || labels[item.reason] || 'не удалось проверить')}</li>`).join('')}${catalog.diagnostics_truncated ? '<li>Показаны первые файлы; диагностика ограничена защитным лимитом.</li>' : ''}</ul></section>`);
    }
    if (projectors.length) {
      details.insertAdjacentHTML('beforeend', `<p>Проекторы mmproj: ${projectors.map(item => `${escapeHtml(item.name)} (${formatWorkspaceFileSize(item.size_bytes)})`).join(', ')}</p>`);
    }
  } catch (_) {
    if (root.isConnected) status.textContent = 'Не удалось безопасно просканировать выбранную папку моделей.';
  }
  if (contentScroller) contentScroller.scrollTop = scrollTop;
  await refreshLocalModelServerStatus();
}
let liveBlenderPollTimer = null;
let liveBlenderActionInFlight = false;
let liveBlenderPendingConfirmation = null;
function liveBlenderSessionId() { return liveTelemetry().snapshot?.state?.session_id || ''; }
function liveBlenderActionNeedsExecutable(action) {
  return ['python', 'render', 'inspect', 'snapshot_packed'].includes(action);
}
function syncLiveBlenderFields() {
  const action = document.getElementById('live-blender-action')?.value || 'inspect';
  const blend = document.querySelector('[data-blender-blend-field]');
  const python = document.querySelector('[data-blender-python-field]');
  const render = document.querySelector('[data-blender-render-field]');
  const version = document.querySelector('[data-blender-version-field]');
  const blendHelp = document.getElementById('live-blender-blend-help');
  if (blend) blend.hidden = !['python','render','inspect','snapshot','snapshot_packed'].includes(action);
  if (blendHelp) blendHelp.hidden = action !== 'python';
  if (python) python.hidden = action !== 'python';
  if (render) render.hidden = action !== 'render';
  if (version) version.hidden = action !== 'restore';
  updateLiveBlenderControls();
}
function updateLiveBlenderControls() {
  const status = window.currentLiveBlenderStatus;
  const snapshot = liveTelemetry().snapshot;
  const state = snapshot?.state || {};
  const action = document.getElementById('live-blender-action')?.value || 'inspect';
  const otherBusy = Boolean(state.busy || state.translation_busy || state.voice_busy);
  const jobRunning = status?.job?.status === 'running';
  const busy = liveBlenderActionInFlight || otherBusy || Boolean(status?.busy) || jobRunning;
  const hasExecutable = Boolean(status?.configured && status?.executable_exists);
  const executableRequired = liveBlenderActionNeedsExecutable(action);
  const canRun = Boolean(status?.component_available && liveBlenderSessionId() && !busy
    && (!executableRequired || hasExecutable));
  const prepare = document.getElementById('live-blender-prepare');
  if (prepare) prepare.disabled = !canRun;
  const stop = document.getElementById('live-blender-stop');
  if (stop) stop.disabled = !jobRunning || liveBlenderActionInFlight;
  for (const id of ['live-blender-executable-browse','live-blender-executable-save','live-blender-executable-clear']) {
    const control = document.getElementById(id);
    if (control) control.disabled = !status || busy;
  }
  const ack = document.getElementById('live-blender-confirm-ack');
  const accept = document.getElementById('live-blender-confirm-accept');
  if (accept) accept.disabled = !ack?.checked || liveBlenderActionInFlight;
}
function liveBlenderActionLabel(action) {
  return ({inspect:'Данные сцены без рендера', render:'Рендер-атлас', python:'Blender Python API',
    snapshot:'Копия .blend', snapshot_packed:'Упаковка ресурсов и копия',
    restore:'Восстановление в новую копию', versions:'Список версий'})[action] || action;
}
function liveBlenderConfirmationDetails(action, args, sessionId) {
  const state = liveTelemetry().snapshot?.state || {};
  const status = window.currentLiveBlenderStatus || {};
  const lines = [
    `Действие: ${liveBlenderActionLabel(action)}`,
    `ID текущего чата: ${sessionId}`,
    `Рабочая папка чата: ${state.workspace_dir || 'не сообщена'}`,
    `Выбранный blender.exe: ${status.executable || 'не выбран'}`,
    `Параметры, отправляемые ядру:\n${JSON.stringify(args, null, 2)}`,
  ];
  if (action === 'python') lines.push('Выполняется произвольный Blender Python. Он может читать и изменять файлы вне папки чата; это не песочница ОС.');
  else if (action === 'render') lines.push('Будет запущен Blender; результаты рендера сохраняются в папке рабочего пространства текущего чата. Входной абсолютный путь может быть вне неё.');
  else if (action === 'inspect') lines.push('Будет запущен Blender для чтения указанной сцены и записи отчёта в папку текущего чата.');
  else if (action === 'snapshot' || action === 'snapshot_packed') lines.push('Создаётся отдельная версия в папке текущего чата; исходная сцена не перезаписывается. Упаковка поддерживает не все типы внешних ресурсов.');
  else if (action === 'restore') lines.push('Сохранённая версия будет скопирована в новый файл; исходная версия не перезаписывается.');
  else if (action === 'versions') lines.push('Операция только читает каталог версий текущего чата.');
  lines.push('Путь к приложению не является границей безопасности. Проверки и разрешения ОС остаются вне этого инструмента.');
  return lines.join('\n\n');
}
function showLiveBlenderConfirmation(kind, sessionId, args = null, jobId = '') {
  const dialog = document.getElementById('live-blender-confirm');
  const details = document.getElementById('live-blender-confirm-details');
  const title = document.getElementById('live-blender-confirm-title');
  const ack = document.getElementById('live-blender-confirm-ack');
  const accept = document.getElementById('live-blender-confirm-accept');
  if (!dialog || !details || !title || !ack || !accept || dialog.open) return false;
  liveBlenderPendingConfirmation = {kind, sessionId, args, jobId};
  title.textContent = kind === 'stop' ? 'Подтвердите остановку Blender' : 'Подтвердите операцию Blender';
  const activeJob = window.currentLiveBlenderStatus?.job;
  details.textContent = kind === 'stop'
    ? `Запросить остановку задачи ${jobId} (${liveBlenderActionLabel(activeJob?.action || 'Blender')}) для чата ${sessionId}. Уже выполненные изменения не откатываются; временные файлы могут остаться.`
    : liveBlenderConfirmationDetails(args.action, args, sessionId);
  ack.checked = false;
  accept.textContent = kind === 'stop' ? 'Подтвердить остановку' : 'Подтвердить и выполнить';
  accept.disabled = true;
  dialog.showModal();
  return true;
}
async function refreshLiveBlenderStatus() {
  const target = document.getElementById('live-blender-status');
  if (!target?.isConnected) return;
  if (liveBlenderPollTimer) { clearTimeout(liveBlenderPollTimer); liveBlenderPollTimer = null; }
  try {
    const sessionId = liveBlenderSessionId();
    const status = await getLiveBlenderStatus(sessionId || undefined);
    if (!target.isConnected) return;
    const currentId = liveBlenderSessionId();
    if (currentId && status.session_id !== currentId) return;
    window.currentLiveBlenderStatus = status;
    const reason = status.unavailable_reason === 'component_not_installed' ? 'поддержка Blender не включена в поставку'
      : status.unavailable_reason === 'disabled_by_session_or_project' ? 'отключён политикой чата или проекта' : 'доступен';
    target.textContent = `Компонент: ${reason}. Файл: ${status.executable || (status.configuration_invalid ? 'сохранённая настройка повреждена' : 'не выбран')} · существует как обычный файл: ${status.executable_exists ? 'да' : 'нет'} · проверка версии не выполнялась. Путь хранится в настройках Desktop.`;
    const executableInput = document.getElementById('live-blender-executable');
    if (executableInput && !executableInput.dataset.userEdited && document.activeElement !== executableInput)
      executableInput.value = status.executable || '';
    const session = document.getElementById('live-blender-session');
    if (session) session.textContent = `Текущий чат: ${status.session_id} · политика проекта: ${status.project_id || 'не назначена'} · область задачи: только этот чат; каталог данных Desktop хранит путь к Blender.`;
    const job = document.getElementById('live-blender-job');
    const output = document.getElementById('live-blender-result');
    if (status.job) {
      if (job) job.textContent = `Задача ${status.job.id} · ${liveBlenderActionLabel(status.job.action)} · ${status.job.status}${status.job.started_at ? ` · начата ${status.job.started_at}` : ''}${status.job.finished_at ? ` · завершена ${status.job.finished_at}` : ''}`;
      if (output) { output.hidden = !status.job.result; output.textContent = status.job.result || ''; }
    } else {
      if (job) job.textContent = 'Для этого чата нет сохранённой задачи Blender.';
      if (output) { output.hidden = true; output.textContent = ''; }
    }
    updateLiveBlenderControls();
    if (status.busy && target.isConnected)
      liveBlenderPollTimer = setTimeout(refreshLiveBlenderStatus, 900);
  } catch (error) {
    if (target.isConnected) {
      target.textContent = error?.message || 'Не удалось получить статус Blender.';
      updateLiveBlenderControls();
      liveBlenderPollTimer = setTimeout(refreshLiveBlenderStatus, 1800);
    }
  }
}
function mountLiveBlender() {
  if (liveBlenderPollTimer) { clearTimeout(liveBlenderPollTimer); liveBlenderPollTimer = null; }
  document.getElementById('live-blender-confirm')?.addEventListener('close', () => {
    liveBlenderPendingConfirmation = null;
  });
  window.currentLiveBlenderStatus = null;
  syncLiveBlenderFields();
  refreshLiveBlenderStatus();
}
function collectLiveBlenderArgs() {
  const action = document.getElementById('live-blender-action')?.value || '';
  const args = {action};
  if (['python','render','inspect','snapshot','snapshot_packed'].includes(action)) {
    const blend = String(document.getElementById('live-blender-blend')?.value || '').trim();
    if (!blend && action !== 'python') throw new Error('Укажите файл .blend для этой операции.');
    if (blend) args.blend = blend;
  }
  if (action === 'python') {
    const code = String(document.getElementById('live-blender-code')?.value || '');
    if (!code.trim() || code.length > 12000) throw new Error('Введите Blender Python-код длиной до 12 000 символов.');
    args.code = code;
  }
  if (action === 'render') {
    args.level = document.getElementById('live-blender-level')?.value || 'solid';
    args.views = String(document.getElementById('live-blender-views')?.value || '').trim();
    if (!args.views) throw new Error('Укажите хотя бы один ракурс.');
  }
  if (action === 'restore') {
    args.version = String(document.getElementById('live-blender-version')?.value || '').trim();
    if (!/^[0-9a-f]{32}$/.test(args.version)) throw new Error('Введите полный ID версии из 32 шестнадцатеричных символов.');
  }
  if (!['python','render','inspect','snapshot','snapshot_packed','restore','versions'].includes(action))
    throw new Error('Выберите поддерживаемое действие Blender.');
  return args;
}
async function confirmLiveBlenderAction() {
  const pending = liveBlenderPendingConfirmation;
  const dialog = document.getElementById('live-blender-confirm');
  const ack = document.getElementById('live-blender-confirm-ack');
  const accept = document.getElementById('live-blender-confirm-accept');
  if (!pending || !ack?.checked || liveBlenderActionInFlight) return;
  if (pending.sessionId !== liveBlenderSessionId()) {
    liveBlenderPendingConfirmation = null;
    dialog?.close();
    const job = document.getElementById('live-blender-job');
    if (job) job.textContent = 'Чат изменился до подтверждения; операция не запускалась. Откройте Blender ещё раз для текущего чата.';
    return;
  }
  liveBlenderPendingConfirmation = null;
  dialog?.close();
  liveBlenderActionInFlight = true;
  if (accept) accept.disabled = true;
  updateLiveBlenderControls();
  const job = document.getElementById('live-blender-job');
  try {
    if (pending.kind === 'stop') {
      await stopLiveBlenderAction(pending.sessionId, pending.jobId, true);
      if (job?.isConnected) job.textContent = 'Запрос остановки принят; проверяю состояние задачи…';
    } else {
      if (job?.isConnected) job.textContent = 'Подтверждённая операция отправлена; автоматического повтора не будет.';
      await startLiveBlenderAction(pending.sessionId, pending.args, true);
    }
    await refreshLiveBlenderStatus();
  } catch (error) {
    if (job?.isConnected) job.textContent = `${error?.message || 'Операция не выполнена.'} Повторно запускать автоматически нельзя; проверяю только статус.`;
    await refreshLiveBlenderStatus();
  } finally {
    liveBlenderActionInFlight = false;
    updateLiveBlenderControls();
  }
}
function renderLocalModelPlan(target, response) {
  if (!target?.isConnected) return;
  const plan = response.plan || {};
  const metrics = [
    ['Статус оценки', plan.memory_verdict || 'неизвестно'],
    ['Контекст', `${response.context_tokens} токенов`],
    ['Авторазмещение GPU', `${plan.gpu_layers_auto ?? 0} слоёв · ${plan.gpu_blocks_auto ?? 0}/${plan.gpu_blocks_total ?? 0} блоков`],
    ['Свободная VRAM', plan.vram_measured ? formatLocalGiB(plan.vram_available_gib) : 'не измерена'],
    ['Свободная RAM', plan.ram_measured ? formatLocalGiB(plan.ram_available_gib) : 'не измерена'],
    ['Оценка RAM с резервом', formatLocalGiB(plan.ram_required_with_reserve_gib)],
    ['KV-кэш', formatLocalGiB(plan.kv_cache_gib)],
    ['Профиль размеров весов', plan.exact_weight_profile ? 'прочитан из GGUF' : 'оценочный fallback'],
    ['Vision-проектор', plan.vision_projector_in_ram ? 'учтён в RAM' : 'не учитывался'],
  ];
  target.innerHTML = `<h3>Оценка для ${escapeHtml(response.model || '')}</h3><dl class="local-model-plan">${metrics.map(([label, value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`).join('')}</dl><p>${escapeHtml(response.note || '')}</p>`;
}
function liveMemoryPage() {
  return `<section class="section-screen live-memory"><h1>Память и контекст</h1><p>Показывает оценку контекста текущего чата. Автоматический порог и правила сжатия задаются существующим Python-ядром и здесь не меняются.</p><section class="settings-card"><h2>Текущий чат</h2><div id="live-context-data" role="status" aria-live="polite">Загрузка оценки контекста…</div><div class="live-memory-actions"><button type="button" id="live-context-refresh">Обновить оценку</button> <button type="button" id="live-context-compact">Сжать контекст через ядро</button></div><p id="live-context-status" role="status" aria-live="polite"></p></section><section class="settings-card"><h2>Что именно считается памятью</h2><p>Здесь отображаются сообщения и compaction текущего чата. Оценка использует существующие функции ядра <code>_est_tokens</code>, usage-калибровку и <code>_ctx_used</code>, поэтому это ориентир, а не точный tokenizer-подсчёт.</p><p>Ручное сжатие вызывает тот же <code>_auto_compact</code>/<code>/compact</code>, сохраняет историю и не меняет автоматический порог. Оно отправит историю текущего чата на настроенный локальный OpenAI-совместимый endpoint; если endpoint проксирует внешний платный сервис, возможны передача данных и расходы. При неопределённом результате автоповтора нет.</p><p>Пользовательские <code>MY_NOTES.md</code> сейчас не загружаются в контекст; эта страница не читает и не редактирует их.</p></section></section>`;
}
function renderLiveContext(context) {
  const target = document.getElementById('live-context-data');
  if (!target?.isConnected) return;
  const finite = value => Number.isFinite(Number(value)) ? Number(value) : null;
  const used = finite(context?.used_tokens), limit = finite(context?.limit_tokens);
  const percent = finite(context?.percent), trigger = finite(context?.compact_trigger_percent);
  const bar = percent === null ? 0 : Math.max(0, Math.min(100, percent));
  const details = [
    ['Использовано по оценке ядра', `${used ?? '—'} / ${limit ?? '—'} токенов`],
    ['Оценка бюджета', percent === null ? 'неизвестно' : `${percent.toFixed(1)}%`],
    ['Порог автоматического compaction', trigger === null ? 'неизвестно' : `${trigger.toFixed(1)}%`],
    ['Сообщений в текущей истории', finite(context?.message_count) ?? '—'],
    ['Калибровка фактическим usage', context?.calibrated ? 'есть' : 'нет · отображается базовая оценка'],
    ['Состояние безопасного повтора', context?.compact_blocked ? 'последняя попытка неопределённа; автоматический повтор заблокирован' : 'блокировки нет'],
  ];
  target.innerHTML = `<progress max="100" value="${bar}" aria-label="Оценка использования контекста"></progress><dl class="local-model-plan">${details.map(([label,value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`).join('')}</dl><p>Метод: ${escapeHtml(context?.method || 'не сообщён')}. Значение может отличаться от tokenizer модели.</p>`;
  const button = document.getElementById('live-context-compact');
  if (button) button.disabled = Boolean(context?.busy || !limit);
}
async function mountLiveMemory() {
  const status = document.getElementById('live-context-status');
  const target = document.getElementById('live-context-data');
  if (status) status.textContent = 'Читаю оценку без изменения истории…';
  try {
    const context = await getLiveContext();
    if (!target?.isConnected) return;
    renderLiveContext(context);
    if (status) status.textContent = 'Оценка обновлена; история не изменена.';
  } catch (error) {
    if (status) status.textContent = `Не удалось получить оценку: ${error.message}`;
    if (target?.isConnected) target.textContent = 'Данные контекста недоступны.';
  }
}
async function mountLiveSearchDiagnostics() {
  const target = document.getElementById('live-search-diagnostics-data');
  const statusNode = document.getElementById('live-search-diagnostics-status');
  if (!target?.isConnected) return;
  if (statusNode) statusNode.textContent = 'Читаю последний локальный снимок; сетевой запрос не выполняется…';
  try {
    const result = await getLiveSearchDiagnostics();
    if (!target.isConnected) return;
    const search = result.search || {};
    const stateLabels = {not_checked:'поиск ещё не выполнялся', running:'поиск выполняется', results:'результаты получены', no_results:'результаты не получены', network_error:'сетевые ошибки у источников'};
    const engineLabels = {results:'ответил', no_results:'ответ без результатов', network_error:'нет связи', error:'ошибка источника', irrelevant:'ответил; результаты отфильтрованы'};
    const tools = (result.network_tools || []).map(item => `${item.id}: ${item.available ? 'доступен по текущим ограничениям' : 'недоступен (' + (item.unavailable_reason || 'неизвестно') + ')'}`);
    const engines = (search.engines || []).map(item => `<li><strong>${escapeHtml(item.id)}</strong> — ${escapeHtml(engineLabels[item.status] || item.status)} · сырых: ${Number(item.raw_count) || 0}, релевантных: ${Number(item.relevant_count) || 0}</li>`).join('');
    target.innerHTML = `<p>Статус: ${escapeHtml(stateLabels[search.status] || search.status || 'неизвестен')}</p><p>Последняя проверка: ${escapeHtml(search.completed_at || search.started_at || 'нет данных')} · длительность: ${search.elapsed_ms === null || search.elapsed_ms === undefined ? 'неизвестна' : `${Number(search.elapsed_ms) || 0} мс`}</p><p>Подобрано результатов: ${escapeHtml(search.result_count ?? 'неизвестно')} · источники: ${escapeHtml((search.selected_engines || []).join(', ') || 'нет')}</p><ul>${engines || '<li>Пока нет данных по источникам.</li>'}</ul><p>Доступность сетевых инструментов: ${escapeHtml(tools.join(' · ') || 'не сообщена')}</p>`;
    if (statusNode) statusNode.textContent = 'Снимок обновлён. Запрос, URL, выдержки и детали сетевых ошибок не сохраняются в этой панели.';
  } catch (_) {
    if (statusNode) statusNode.textContent = 'Не удалось получить снимок диагностики.';
    if (target.isConnected) target.textContent = 'Диагностика недоступна.';
  }
}
function liveDiagnosticsPage() {
  const {provider, snapshot} = liveTelemetry();
  return `<section class="section-screen live-diagnostics"><h1>Диагностика</h1><section class="settings-card"><h2>Локальное подключение</h2><p>Сервер: ${provider?.ready ? 'отвечает' : 'не готов или недоступен'}</p><p>Модель сервера: ${escapeHtml(provider?.model_id || 'не сообщена')}</p><p>Рабочая папка текущего чата: ${escapeHtml(snapshot?.state?.workspace_dir || 'неизвестна')}</p><button type="button" id="live-diagnostics-refresh">Проверить подключение</button></section><section class="settings-card" id="live-search-diagnostics"><h2>Интернет-поиск</h2><p>Показывается последний агрегированный статус существующего web_search; обновление панели не проверяет интернет и не отправляет запрос. Запросы, URL, фрагменты страниц и подробности ошибок не раскрываются.</p><button type="button" id="live-search-diagnostics-refresh">Обновить снимок</button><p id="live-search-diagnostics-status" role="status">Снимок не загружен.</p><div id="live-search-diagnostics-data" aria-live="polite">Загрузка…</div></section><section class="settings-card"><h2>Логи KoboldCpp</h2><p>Логи могут содержать личные данные или секреты. Они считываются только по запросу и никуда не отправляются. Внешние процессы приложением не запускаются и не останавливаются.</p><label>Порт <select id="live-log-port"><option value="5001">5001 · основная модель</option></select></label> <button type="button" id="live-log-load">Показать хвост лога</button><p id="live-log-status" role="status">Лог не запрошен.</p><pre id="live-log-text" tabindex="0"></pre></section></section>`;
}
function liveProjectsPage() {
  return `<section class="section-screen live-projects"><h1>Политики проектов</h1><p>Политики только ограничивают возможности текущих чатов и не отменяют разрешения. Это не песочница ОС. Здесь нет группировки файлов или управления папками.</p><div id="live-projects-list" role="status">Загрузка…</div></section>`;
}
async function mountLiveProjects() {
  const target = document.getElementById('live-projects-list');
  try {
    const data = await listLiveProjects(); if (!target?.isConnected) return;
    const controls = disabled => Object.entries(projectComponents).map(([id,label]) => `<label><input type="checkbox" name="${id}" ${disabled.includes(id) ? 'checked' : ''}> Запретить: ${label}</label>`).join('');
    target.innerHTML = `<p>Текущая политика: ${escapeHtml(data.project_id || 'не назначена')}</p><form id="live-project-create" class="settings-card"><h2>Создать политику</h2>${controls([])}<button type="submit">Создать</button></form>${data.project_id ? '<button type="button" id="live-project-unassign">Отвязать от текущего чата</button>' : ''}${data.projects.map(p => `<form class="settings-card live-project-form" data-project-id="${escapeHtml(p.id)}"><h2>Политика ${escapeHtml(p.id)}</h2>${controls(p.disabled_components)}<button type="submit">Сохранить ограничения</button> <button type="button" data-project-assign="${escapeHtml(p.id)}">Назначить текущему чату</button></form>`).join('')}`;
    target.dataset.sessionId = data.session_id;
  } catch (_) { if (target?.isConnected) target.textContent = 'Не удалось загрузить политики.'; }
}
function liveHistoryPage() {
  return `<section class="section-screen live-history"><h1>История чатов</h1><p>Поиск по названию и краткому описанию. Удаляется запись чата, файлы рабочей папки остаются.</p><div class="section-toolbar"><input id="live-history-search" placeholder="Поиск в истории" aria-label="Поиск в истории"><button type="button" id="live-history-new">Новый чат</button></div><div id="live-history-list" role="status">Загрузка истории…</div></section>`;
}
async function mountLiveHistory() {
  const target = document.getElementById('live-history-list');
  try {
    const {sessions, session_id} = await listLiveSessions();
    if (!target?.isConnected) return;
    const search = document.getElementById('live-history-search');
    const paint = () => {
      const query = search.value.trim().toLocaleLowerCase();
      const filtered = sessions.filter(s => [s.title,s.preview,s.id].some(v => String(v || '').toLocaleLowerCase().includes(query)));
      target.innerHTML = filtered.map(s => `<section class="settings-card history-entry"><div><h2>${escapeHtml(s.title || s.preview || 'Новый чат')}</h2><p>${escapeHtml(s.preview || '')}</p><small>${escapeHtml(s.updated || s.created || '')} · ${escapeHtml(s.count || 0)} сообщ. ${s.id === session_id ? '· текущий' : ''}</small></div><div class="history-actions"><button type="button" data-history-action="open" data-session-id="${escapeHtml(s.id)}">Открыть</button><button type="button" data-history-action="rename" data-session-id="${escapeHtml(s.id)}" data-title="${escapeHtml(s.title || '')}">Переименовать</button><button type="button" data-history-action="delete" data-session-id="${escapeHtml(s.id)}">Удалить запись</button></div></section>`).join('') || '<p>Чаты не найдены.</p>';
    };
    search.addEventListener('input', paint); paint();
  } catch (_) { if (target?.isConnected) target.textContent = 'Не удалось получить историю. Проверьте связь с ядром и откройте раздел снова.'; }
}
function liveTasksPage() {
  return `<section class="section-screen live-tasks"><h1>Фоновые задачи</h1><p>Очередь фоновых заданий в старом ядре отсутствует. Здесь отображается только единственный активный ход текущего чата; новая задача не запускается автоматически.</p><section class="settings-card"><h2>Текущая операция</h2><p id="live-task-none" role="status">Нет активного хода.</p><div id="live-task-active" hidden><p id="live-task-state"></p><p>Сессия: <code id="live-task-session"></code></p><p>Запрос: <code id="live-task-request"></code></p><p>Время выполнения: <span id="live-task-elapsed"></span></p><p>Инструменты текущего хода:</p><ul id="live-task-tools"></ul><p id="live-task-permission"></p><button type="button" id="live-task-stop">Остановить текущий ход</button></div></section><p>Подтверждения и ограничения остаются в общем интерфейсе чата. Параллельные задания и отдельная очередь не реализованы.</p></section>`;
}
function liveSubagentsPage() {
  return `<section class="section-screen live-subagents"><h1>Субагенты</h1>
    <p>Монитор встроенного <code>run_agent</code> в текущем чате. Субагент выполняется внутри того же запроса, использует выбранный workspace и действующие разрешения; вложенный запуск запрещён.</p>
    <section class="settings-card"><h2>Активные вызовы</h2><p id="live-subagents-current-empty" role="status" aria-live="polite">Получение состояния…</p><div id="live-subagents-current"></div><p>Если субагент ждёт подтверждение инструмента, откройте чат. Остановить можно весь текущий ход в разделе «Фоновые задачи».</p><button type="button" data-page="chat">Открыть чат и подтверждения</button> <button type="button" data-page="tasks">Открыть фоновые задачи</button></section>
    <section class="settings-card"><h2>Вызовы текущего чата</h2><div id="live-subagents-history" role="status" aria-live="polite">Получение истории вызовов…</div></section>
    <p>История ограничена текущим чатом; просмотр не запускает субагентов и не добавляет инструментам разрешения.</p>
  </section>`;
}
function makeLiveSubagentCard(tool, active = false, elapsed = null, permissionPending = false) {
  const entry = document.createElement('article');
  entry.className = 'live-subagent-entry';
  const status = String(tool?.status || (active ? 'running' : 'done'));
  const statusText = active && permissionPending ? 'Ожидает подтверждение' : status === 'running' ? 'Выполняется' : status === 'blocked' ? 'Заблокирован' : status === 'failed' || status === 'error' ? 'Ошибка' : 'Вызов завершён';
  const heading = document.createElement('h3'); heading.textContent = `Субагент · ${statusText}`;
  const task = document.createElement('p'); task.className = 'live-subagent-task';
  task.textContent = String(tool?.args?.task || 'Задача не передана').slice(0, 4000);
  entry.append(heading, task);
  const measured = typeof tool?.elapsed === 'number' && Number.isFinite(tool.elapsed) ? tool.elapsed : elapsed;
  if (typeof measured === 'number' && Number.isFinite(measured) && measured >= 0) {
    const duration = document.createElement('small'); duration.textContent = `Время: ${measured.toFixed(1)} с`; entry.append(duration);
  }
  const result = String(tool?.result || '');
  if (result) { const output = document.createElement('pre'); output.className = 'live-subagent-result'; output.textContent = result.slice(0, 24000); entry.append(output); }
  return entry;
}
function renderLiveSubagents() {
  const activeRoot = document.getElementById('live-subagents-current');
  const empty = document.getElementById('live-subagents-current-empty');
  const history = document.getElementById('live-subagents-history');
  if (!activeRoot?.isConnected || !empty?.isConnected || !history?.isConnected) return;
  const {snapshot, elapsed} = liveTelemetry();
  const active = Array.isArray(snapshot?.active?.tools) ? snapshot.active.tools.filter(tool => tool?.name === 'run_agent') : [];
  const currentFingerprint = JSON.stringify([snapshot?.active?.request_id || '', active.map(tool => [tool.id, tool.status, tool.args?.task, tool.result]),
    snapshot?.active?.permission?.id || '', active.length ? Math.floor(Number(elapsed) || 0) : -1]);
  if (activeRoot.dataset.fingerprint !== currentFingerprint) {
    activeRoot.dataset.fingerprint = currentFingerprint; activeRoot.replaceChildren();
    for (const tool of active) activeRoot.append(makeLiveSubagentCard(tool, true, elapsed, Boolean(snapshot?.active?.permission)));
  }
  empty.textContent = !snapshot ? 'Подключение к локальному ядру…' : active.length ? '' : snapshot.active
    ? 'В текущем ходе пока нет вызовов run_agent.' : 'Нет активного вызова субагента.';
  const completed = [];
  for (const message of (snapshot?.state?.messages || []).slice(-300)) {
    const tools = Array.isArray(message?.details?.tools) ? message.details.tools : [];
    for (const tool of tools) if (tool?.name === 'run_agent') completed.push(tool);
  }
  const recent = completed.slice(-50);
  const historyFingerprint = JSON.stringify(recent.map(tool => [tool.id, tool.status, tool.args?.task, tool.result, tool.elapsed]));
  if (history.dataset.fingerprint !== historyFingerprint) {
    history.dataset.fingerprint = historyFingerprint; history.replaceChildren();
    for (const tool of recent.slice().reverse()) history.append(makeLiveSubagentCard(tool));
    if (!recent.length) history.textContent = snapshot ? 'В текущем чате ещё нет вызовов субагента.' : 'История появится после подключения.';
  }
}
function renderLiveTaskSnapshot() {
  const current = document.getElementById('live-task-active');
  const empty = document.getElementById('live-task-none');
  if (!current?.isConnected || !empty?.isConnected) return;
  const {snapshot, elapsed} = liveTelemetry();
  const active = snapshot?.active;
  if (!active) {
    if (current.dataset.fingerprint === 'idle') return;
    current.dataset.fingerprint = 'idle'; current.hidden = true; empty.hidden = false;
    empty.textContent = 'Нет активного хода.';
    return;
  }
  const seconds = Math.max(0, Math.floor(Number(elapsed) || 0));
  const tools = Array.isArray(active.tools) ? active.tools.slice(-12) : [];
  const fingerprint = JSON.stringify([active.session_id, active.request_id, seconds,
    tools.map(item => [item.id, item.name, item.status]), active.permission?.id || '']);
  if (current.dataset.fingerprint === fingerprint) return;
  current.dataset.fingerprint = fingerprint; current.hidden = false; empty.hidden = true;
  document.getElementById('live-task-state').textContent = active.permission ? 'Ход ожидает решения по разрешению.' : 'Ход выполняется.';
  document.getElementById('live-task-session').textContent = String(active.session_id || 'неизвестно');
  document.getElementById('live-task-request').textContent = String(active.request_id || 'неизвестно');
  document.getElementById('live-task-elapsed').textContent = `${seconds} с`;
  const list = document.getElementById('live-task-tools'); list.replaceChildren();
  for (const tool of tools) {
    const row = document.createElement('li');
    const label = tool.name === 'run_agent' ? 'Субагент' : tool.name || 'Инструмент';
    row.textContent = `${label} · ${tool.status || 'выполняется'}`; list.append(row);
  }
  if (!tools.length) list.textContent = 'Инструменты пока не запускались.';
  document.getElementById('live-task-permission').textContent = active.permission
    ? 'Ожидает подтверждения в диалоге чата.' : '';
}
function liveSkillsPage() {
  return `<section class="section-screen live-skills"><h1>Навыки ядра</h1><p>Список построен по статическому Python-реестру инструментов. Документ навыка читается только после явного нажатия и отображается как обычный текст. MY_NOTES.md не читается и не изменяется.</p><div id="live-skills-list" role="status">Загрузка реестра навыков…</div></section>`;
}
async function mountLiveSkills() {
  const target = document.getElementById('live-skills-list');
  try {
    const skills = await listLiveSkills(); if (!target?.isConnected) return;
    const reasons = {disabled_for_session:'Отключён для чата', disabled_for_project:'Отключён политикой проекта', disabled_in_mode:'Недоступен в текущем режиме', vision_not_configured:'Vision не настроен', not_installed:'Компонент не установлен'};
    target.innerHTML = skills.map(skill => `<section class="settings-card skill-card" data-skill-card="${escapeHtml(skill.id)}"><h2>${escapeHtml(skill.id)}</h2><p>Файл: ${skill.available ? 'найден' : 'не найден'} · MY_NOTES.md: ${skill.notes_available ? 'есть; не читается интерфейсом' : 'нет'}</p><p>Инструменты: ${skill.tools.map(tool => `${escapeHtml(tool.id)} — ${tool.available ? 'доступен' : escapeHtml(reasons[tool.unavailable_reason] || tool.unavailable_reason || 'недоступен')}`).join(' · ')}</p><button type="button" data-skill-document="${escapeHtml(skill.id)}" ${skill.available ? '' : 'disabled'}>Показать SKILL.md</button><pre class="skill-document" hidden></pre></section>`).join('') || '<p>В Python-реестре нет связанных навыков.</p>';
  } catch (_) { if (target?.isConnected) target.textContent = 'Не удалось получить список навыков ядра.'; }
}
function liveDictionaryCard() {
  const module = liveDictionaryStatus;
  const snapshotReady = Boolean(liveTelemetry().snapshot?.state);
  const installed = module?.installed === true;
  const enabled = installed && module?.enabled === true;
  const reasonText = {
    not_installed:'Не установлен; ничего не загружается автоматически.',
    ok:enabled ? 'Установлен и включён.' : 'Установлен, но выключен.',
    unsafe_path:'Каталог модуля небезопасен или является ссылкой; запись и удаление заблокированы.',
    invalid_files:'Состав данных повреждён или изменён; восстановление будет проверено перед заменой.',
    invalid_manifest:'Манифест или контрольная сумма не прошли проверку.',
    invalid_dictionary:'Формат словаря не прошёл проверку.',
  };
  const source = escapeHtml(module?.source_url || 'https://github.com/vzakaznikov/english-russian-dictionary-for-programmers');
  const count = Number.isSafeInteger(module?.entry_count) ? module.entry_count : null;
  let controls = '<p role="status">Проверяем локальный статус модуля…</p>';
  if (module) {
    if (installed) {
      controls = `<p class="dictionary-state" role="status">${escapeHtml(reasonText[module.reason] || (enabled ? 'Установлен и включён.' : 'Установлен, но выключен.'))}${count === null ? '' : ` Записей: ${count}.`}</p>
      <label class="check-row"><input type="checkbox" data-dictionary-enabled ${enabled ? 'checked' : ''} ${dictionaryActionBusy || !snapshotReady ? 'disabled' : ''}> Включить локальный пункт в контекстном меню</label>
      <button type="button" class="button-secondary" data-dictionary-action="uninstall" ${dictionaryActionBusy || !snapshotReady ? 'disabled' : ''}>Удалить словарь</button>
      ${module.reason !== 'ok' ? `<div class="dictionary-consent"><label><input type="checkbox" data-dictionary-consent ${dictionaryConsent ? 'checked' : ''} ${dictionaryActionBusy || !snapshotReady ? 'disabled' : ''}> Подтверждаю восстановление закреплённых файлов словаря. История и файлы чатов не затрагиваются.</label><button type="button" class="button-secondary" data-dictionary-action="restore" ${!dictionaryConsent || dictionaryActionBusy || !snapshotReady ? 'disabled' : ''}>Восстановить словарь</button></div>` : ''}`;
    } else {
      const restore = module.reason && module.reason !== 'not_installed';
      controls = `<p class="dictionary-state" role="status">${escapeHtml(reasonText[module.reason] || (restore ? 'Данные требуют проверки.' : 'Не установлен; ничего не загружается автоматически.'))}</p>
      ${restore ? `<label class="dictionary-consent"><input type="checkbox" data-dictionary-consent ${dictionaryConsent ? 'checked' : ''} ${dictionaryActionBusy || !snapshotReady ? 'disabled' : ''}> Подтверждаю замену только проверенных файлов словаря; данные чатов и рабочие папки не затрагиваются.</label>
      <button type="button" class="button-secondary" data-dictionary-action="restore" ${!dictionaryConsent || dictionaryActionBusy || !snapshotReady || module.reason === 'unsafe_path' ? 'disabled' : ''}>Восстановить словарь из закреплённой версии</button>`
      : `<label class="dictionary-consent"><input type="checkbox" data-dictionary-consent ${dictionaryConsent ? 'checked' : ''} ${dictionaryActionBusy || !snapshotReady ? 'disabled' : ''}> Согласен загрузить около 6 КБ текста и лицензию с GitHub. Сеть используется только для установки; поиск остаётся офлайн.</label>
      <button type="button" class="button-primary" data-dictionary-action="install" ${!dictionaryConsent || dictionaryActionBusy || !snapshotReady ? 'disabled' : ''}>Установить опциональный словарь</button>`}`;
    }
  }
  return `<section class="settings-card dictionary-card"><div class="dictionary-heading"><div><h2>Англо-русский технический словарь</h2><p>Опциональные текстовые данные. Поиск локальный: без LLM, сетевого запроса и записи в историю чата.</p></div><span class="dictionary-badge">${enabled ? 'ВКЛЮЧЁН' : installed ? 'ВЫКЛЮЧЕН' : 'НЕ УСТАНОВЛЕН'}</span></div>
  <p>Источник: <a href="${source}" target="_blank" rel="noreferrer">English-Russian Dictionary For Programmers and Software Engineers</a> · ${escapeHtml(module?.attribution || 'vzakaznikov')} · MIT. Закреплённый commit и SHA-256 проверяются до установки; обновлений автоматически нет.</p>
  <p>Дополнение Ai-lokai содержит только короткие общеупотребительные UI-термины и распространяется по лицензии репозитория MIT. Пакет не является исполняемым кодом, не входит в обязательную установку и хранится отдельно от чатов.</p>
  ${controls}<p id="dictionary-action-status" role="status">${escapeHtml(dictionaryUiMessage)}</p>
  <details><summary>Атрибуция, лицензия и приватность</summary><p>Данные upstream и текст MIT License сохраняются рядом с базой. Версия источника: ${escapeHtml(module?.upstream_commit || 'cfc90b26428a735ce616abf189a505cf077e14db')}. Установка обращается только к GitHub после явного согласия. Поиск использует локальный файл установленного модуля; выделенный текст не попадает в чат.</p></details></section>`;
}
function liveModulesPage() {
  return `<section class="section-screen live-modules"><h1>Модули</h1><p>Управление опциональными модулями и данными. Установка не запускается автоматически.</p><div id="live-modules-manager" role="status">Проверяем локальный статус…</div><section class="settings-card"><h2>Компоненты Desktop</h2><p>Инструменты и Skills ядра показывают фактическую доступность отдельно от временного состояния сервера. Сессионные ограничения настраиваются в параметрах чата и повторно проверяются ядром. Этот экран пока управляет только словарным модулем; он не устанавливает сторонний исполняемый код и не меняет историю или файлы пользователя.</p></section></section>`;
}
async function mountLiveModules() {
  const target = document.getElementById('live-modules-manager');
  if (!target) return;
  const request = ++dictionaryMountRequest;
  try {
    const status = await getLiveDictionaryStatus();
    if (request !== dictionaryMountRequest || !target.isConnected) return;
    liveDictionaryStatus = status;
    target.removeAttribute('role');
    target.innerHTML = liveDictionaryCard();
  } catch (_) {
    if (request === dictionaryMountRequest && target.isConnected)
      target.textContent = 'Не удалось проверить локальное состояние модуля. Ничего не устанавливалось.';
  }
}
async function refreshDictionaryStatus() {
  const request = ++dictionaryMountRequest;
  try {
    const status = await getLiveDictionaryStatus();
    if (request !== dictionaryMountRequest) return null;
    liveDictionaryStatus = status;
    if (document.getElementById('live-modules-manager')) {
      const target = document.getElementById('live-modules-manager');
      target.removeAttribute('role'); target.innerHTML = liveDictionaryCard();
    }
    return status;
  } catch (_) { return null; }
}
function liveToolsPage() {
  return `<section class="section-screen live-tools"><h1>Инструменты</h1><p>Фактический реестр Python для текущего чата. Доступность не отменяет разрешений и подтверждений; запуск выполняется только через ядро.</p><div id="live-tools-list" role="status">Загрузка реестра…</div></section>`;
}
async function mountLiveTools() {
  const target = document.getElementById('live-tools-list');
  try {
    const tools = await listLiveCapabilities();
    if (!target?.isConnected) return;
    const reasons = {disabled_for_session:'Отключён для чата', disabled_for_project:'Отключён политикой проекта', disabled_in_mode:'Недоступен в текущем режиме', vision_not_configured:'Vision не настроен', not_installed:'Компонент не установлен'};
    target.innerHTML = tools.map(item => `<section class="settings-card"><h2>${escapeHtml(item.id)}</h2><p>${item.available ? 'Доступен в текущем режиме' : escapeHtml(reasons[item.unavailable_reason] || item.unavailable_reason || 'Недоступен')}</p><p>${escapeHtml(item.instructions || '')}</p><p>Компонент: ${escapeHtml(item.component)} · Проверка: ${escapeHtml(item.permission)}</p>${item.skills?.length ? `<p>Skills: ${item.skills.map(escapeHtml).join(', ')}</p>` : ''}</section>`).join('') || '<p>Реестр пуст.</p>';
  } catch (_) { if (target?.isConnected) target.textContent = 'Не удалось получить реестр. Проверьте подключение к ядру и откройте раздел снова.'; }
}
function renderContent() {
  if (desktopLive && state.page === "translator") state.page = "modules";
  document.getElementById("page-title").textContent = titleFor(state.page);
  document.getElementById("content").innerHTML =
    state.page === "chat" ? (desktopLive ? liveChatPage() : chatPage()) :
      state.page === "translator" ? (desktopLive ? liveTranslatorPage() : sectionPage("translator")) :
      state.page === "voice" ? (desktopLive ? liveVoicePage() : sectionPage("voice")) :
      state.page === "agents" ? (desktopLive ? liveSubagentsPage() : sectionPage("agents")) :
      (desktopLive ? (state.page === "settings" ? liveSettings() : state.page === "tools" ? liveToolsPage() : state.page === "skills" ? liveSkillsPage() : state.page === "tasks" ? liveTasksPage() : state.page === "history" ? liveHistoryPage() : state.page === "projects" ? liveProjectsPage() : state.page === "diagnostics" ? liveDiagnosticsPage() : state.page === "memory" ? liveMemoryPage() : state.page === "local" ? liveLocalModelsPage() : state.page === "blender" ? liveBlenderPage() : state.page === "cost" ? liveCostPage() : state.page === "modules" ? liveModulesPage() : '<section class="section-screen"><h1>В разработке</h1><p>Этот раздел пока не подключён к реальным данным.</p></section>') : sectionPage(state.page));
  if (desktopLive && state.page === "chat") mountLiveChat();
  if (desktopLive && state.page === "translator") syncLiveTranslatorUi();
  if (desktopLive && state.page === "voice") { syncLiveVoiceUi(); mountLiveVoice(); }
  if (desktopLive && state.page === "agents") renderLiveSubagents();
  if (desktopLive && state.page === "tools") mountLiveTools();
  if (desktopLive && state.page === "skills") mountLiveSkills();
  if (desktopLive && state.page === "tasks") renderLiveTaskSnapshot();
  if (desktopLive && state.page === "history") mountLiveHistory();
  if (desktopLive && state.page === "projects") mountLiveProjects();
  if (desktopLive && state.page === "diagnostics") mountLiveSearchDiagnostics();
  if (desktopLive && state.page === "memory") mountLiveMemory();
  if (desktopLive && state.page === "local") mountLiveLocalModels();
  if (desktopLive && state.page === "blender") mountLiveBlender();
  if (desktopLive && state.page === "modules") mountLiveModules();
  app
    .querySelectorAll("[data-page]")
    .forEach((el) =>
      el.classList.toggle(
        "active",
        el.dataset.page === state.page && el.classList.contains("nav-item"),
      ),
    );
}
function formatWorkspaceFileSize(value) {
  const size = Number(value);
  if (!Number.isFinite(size) || size < 0) return 'размер неизвестен';
  if (size < 1024) return `${size} Б`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} КиБ`;
  return `${(size / (1024 * 1024)).toFixed(1)} МиБ`;
}
function renderWorkspaceFileInventory(sessionId, result) {
  const list = document.getElementById('live-files-list');
  const status = document.getElementById('live-files-status');
  if (!list?.isConnected || !status?.isConnected || list.dataset.sessionId !== sessionId) return;
  list.replaceChildren();
  for (const file of result.files || []) {
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'file-row live-workspace-file';
    button.dataset.workspaceFilePath = file.path; button.dataset.workspaceFileSessionId = sessionId;
    button.textContent = `${file.path} · ${formatWorkspaceFileSize(file.size_bytes)}`;
    list.append(button);
  }
  status.textContent = result.files?.length
    ? `Показано файлов: ${result.files.length}${result.truncated ? ' · список ограничен безопасным пределом' : ''}. Только чтение.`
    : result.truncated ? 'Список ограничен безопасным пределом; файлы могут быть ниже по дереву.' : 'В рабочей папке этого чата файлов нет.';
}
async function mountLiveWorkspaceFiles(force = false) {
  const list = document.getElementById('live-files-list');
  const status = document.getElementById('live-files-status');
  if (!list || !status) return;
  const sessionId = liveTelemetry().snapshot?.state?.session_id;
  list.dataset.sessionId = String(sessionId || '');
  if (!sessionId) { status.textContent = 'Состояние чата ещё не загружено.'; return; }
  const cached = workspaceFileCache.get(sessionId);
  if (cached) renderWorkspaceFileInventory(sessionId, cached.result);
  if (!force && cached && Date.now() - cached.at < 15000) return;
  const request = ++workspaceFileListRequest;
  if (!cached) status.textContent = 'Загрузка списка файлов…';
  try {
    const result = await listLiveWorkspaceFiles(sessionId);
    if (request !== workspaceFileListRequest || !list.isConnected ||
        liveTelemetry().snapshot?.state?.session_id !== sessionId || result.session_id !== sessionId ||
        list.dataset.sessionId !== sessionId) return;
    const value = {files:Array.isArray(result.files) ? result.files : [], truncated:Boolean(result.truncated)};
    workspaceFileCache.set(sessionId, {result:value, at:Date.now()});
    while (workspaceFileCache.size > 8) workspaceFileCache.delete(workspaceFileCache.keys().next().value);
    renderWorkspaceFileInventory(sessionId, value);
  } catch (_) {
    if (request === workspaceFileListRequest && list.isConnected && list.dataset.sessionId === sessionId)
      status.textContent = cached ? 'Не удалось обновить список; показаны ранее найденные файлы.' : 'Не удалось получить список файлов этого чата.';
  }
}
async function previewWorkspaceFile(button) {
  const sessionId = button.dataset.workspaceFileSessionId;
  const path = button.dataset.workspaceFilePath;
  const output = document.getElementById('live-file-preview');
  if (!output || !sessionId || !path) return;
  const request = ++workspaceFilePreviewRequest;
  const title = document.createElement('strong'); title.textContent = path;
  const pre = document.createElement('pre'); pre.textContent = 'Чтение UTF-8 текста…';
  output.replaceChildren(title, pre);
  try {
    const file = await readLiveWorkspaceFile(sessionId, path);
    if (request !== workspaceFilePreviewRequest || !output.isConnected ||
        liveTelemetry().snapshot?.state?.session_id !== sessionId || state.rightTab !== 'files') return;
    pre.textContent = file.text;
    if (file.truncated) {
      const note = document.createElement('p'); note.className = 'muted';
      note.textContent = `Показан первый фрагмент (лимит ${formatWorkspaceFileSize(128 * 1024)}).`;
      output.append(note);
    }
  } catch (_) {
    if (request === workspaceFilePreviewRequest && output.isConnected) {
      pre.textContent = 'Файл недоступен для текстового предпросмотра. Показ содержимого ограничен безопасным чтением UTF-8.';
    }
  }
}
function renderPanel() {
  workspaceFilePreviewRequest++;
  const panel = document.getElementById("work-panel");
  if (!panel) return;
  const scrollTop = panel.scrollTop;
  const openDetails = new Set(Array.from(panel.querySelectorAll('details[open]'), node => node.querySelector('summary')?.textContent || ''));
  panel.innerHTML = workPanel();
  for (const node of panel.querySelectorAll('details')) {
    if (openDetails.has(node.querySelector('summary')?.textContent || '')) node.open = true;
  }
  panel.scrollTop = scrollTop;
  if (desktopLive && state.rightTab === 'files') mountLiveWorkspaceFiles();
}
window.addEventListener('b1-workspace-changed', event => {
  const sessionId = event.detail?.session_id;
  workspaceFileCache.delete(sessionId);
  if (state.rightTab === 'files' && liveTelemetry().snapshot?.state?.session_id === sessionId)
    mountLiveWorkspaceFiles(true);
});
window.addEventListener('b2-telemetry', () => {
  if (!desktopLive) return;
  const {provider, resources, snapshot} = liveTelemetry();
  const last = resources?.samples?.at(-1) || {};
  const pct = x => typeof x === 'number' ? `${x.toFixed(0)}%` : '—';
  const mem = (a,b) => typeof a === 'number' && typeof b === 'number' ? `${(a/1073741824).toFixed(1)}/${(b/1073741824).toFixed(1)} ГБ` : '—';
  const footer = app.querySelector('.footer');
  if (footer) {
    footer.hidden = !state.settings.footerVisible;
    footer.children[0].textContent = provider?.ready ? (provider.model_id || 'Модель подключена; имя не сообщено') : 'Модель недоступна';
    const m = state.settings.resourceMetrics;
    footer.children[1].textContent = [m.cpu && `CPU ${pct(last.cpu_percent)}`, m.ram && `RAM ${mem(last.ram_used,last.ram_total)}`, m.gpu && `GPU ${pct(last.gpu_percent)}`, m.vram && `VRAM ${mem(last.vram_used,last.vram_total)}`, m.shared && `Shared ${typeof last.shared_gpu_bytes === 'number' ? (last.shared_gpu_bytes/1073741824).toFixed(1)+' ГБ' : '—'}`, m.temp && pct(last.gpu_temp_c).replace('%','°C')].filter(Boolean).join(' | ');
    footer.children[1].setAttribute('role','button'); footer.children[1].setAttribute('tabindex','0');
    footer.children[1].setAttribute('aria-label','Открыть ресурсы');
  }
  const panel = document.getElementById('work-panel');
  const selection = window.getSelection();
  const selectingPanelText = selection && !selection.isCollapsed
    && (panel?.contains(selection.anchorNode) || panel?.contains(selection.focusNode));
  if (panel && state.settings.rightOpen && !panel.contains(document.activeElement) && !selectingPanelText) {
    if (state.rightTab !== 'files') renderPanel();
    else {
      const fileList = document.getElementById('live-files-list');
      const currentSession = snapshot?.state?.session_id || '';
      if (fileList && fileList.dataset.sessionId !== currentSession) renderPanel();
    }
  }
  if (state.page === 'tasks') renderLiveTaskSnapshot();
  if (state.page === 'agents') renderLiveSubagents();
  if (state.page === 'translator') syncLiveTranslatorUi();
  if (state.page === 'voice') syncLiveVoiceUi();
});
function rememberPanels() {
  if (!desktopLive) return;
  state.settings.pagePanels[state.page] = {sidebarOpen:state.settings.sidebarOpen, rightOpen:state.settings.rightOpen,
    sidebarWidth:state.settings.sidebarWidth, rightWidth:state.settings.rightWidth, rightTab:state.rightTab};
  saveSettings();
}
function restorePanels(page) {
  if (!desktopLive) return;
  const saved = state.settings.pagePanels[page] || (page === 'chat' ? state.settings : defaults);
  state.settings.sidebarOpen = typeof saved.sidebarOpen === 'boolean' ? saved.sidebarOpen : true;
  state.settings.rightOpen = typeof saved.rightOpen === 'boolean' ? saved.rightOpen : false;
  state.settings.sidebarWidth = clamp(saved.sidebarWidth,190,330,238);
  state.settings.rightWidth = clamp(saved.rightWidth,260,480,310);
  state.rightTab = ['context','files','resources'].includes(saved.rightTab) ? saved.rightTab : 'context';
  applySettings();
  const shell = document.querySelector('.desktop-shell');
  shell?.classList.toggle('left-collapsed', !state.settings.sidebarOpen);
  shell?.classList.toggle('right-collapsed', !state.settings.rightOpen);
}
function navigate(page) {
  if (desktopLive && page !== 'modules') dictionaryConsent = false;
  if (desktopLive && state.page === 'voice' && page !== 'voice') {
    if (liveVoiceRecording || liveVoiceStopping || liveVoiceBusy) {
      notice('Сначала завершите запись или голосовой запрос.');
      return;
    }
    releaseLiveVoiceAudio();
  }
  if (desktopLive && page !== state.page) { rememberPanels(); restorePanels(page); }
  state.page = page;
  renderContent();
  if (desktopLive) renderPanel();
  document.querySelector(".desktop-shell")?.classList.remove("mobile-open");
}
function togglePanel(name) {
  const key = name === "left" ? "sidebarOpen" : "rightOpen";
  state.settings[key] = !state.settings[key];
  rememberPanels();
  saveSettings();
  document
    .querySelector(".desktop-shell")
    .classList.toggle(
      name === "left" ? "left-collapsed" : "right-collapsed",
      !state.settings[key],
    );
  if (name === 'right') {
    const trigger = document.querySelector('.topbar [data-action="toggle-right"]');
    trigger?.setAttribute('aria-label', state.settings.rightOpen ? 'Закрыть данные чата' : 'Открыть данные чата');
    trigger?.setAttribute('aria-expanded', String(state.settings.rightOpen));
  }
}
function setupResizers() {
  for (const [selector, side, key, min, max] of [
    [".left-resize", "left", "sidebarWidth", 190, 330],
    [".right-resize", "right", "rightWidth", 260, 480],
  ]) {
    const handle = document.querySelector(selector);
    handle.addEventListener("pointerdown", (event) => {
      event.preventDefault();
      handle.setPointerCapture(event.pointerId);
      const start = event.clientX;
      const width = state.settings[key];
      const move = (e) => {
        state.settings[key] = clamp(
          width + (side === "left" ? e.clientX - start : start - e.clientX),
          min,
          max,
          width,
        );
        applySettings();
      };
      const stop = () => {
        handle.removeEventListener("pointermove", move);
        rememberPanels();
        saveSettings();
      };
      handle.addEventListener("pointermove", move);
      handle.addEventListener("pointerup", stop, { once: true });
      handle.addEventListener("pointercancel", stop, { once: true });
    });
    handle.addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
      event.preventDefault();
      const delta = event.key === "ArrowRight" ? 10 : -10;
      state.settings[key] = clamp(
        state.settings[key] + delta * (side === "left" ? 1 : -1),
        min,
        max,
        state.settings[key],
      );
      applySettings();
      rememberPanels();
      saveSettings();
    });
  }
}
// Timers simulate UI states only; no model, tools, or operating-system process is invoked.
let streamTimer = null;
let taskTimer = null;
let activeStream = null;
const streamSample =
  'Это **демонстрационный поток**, а не ответ модели.\n\n- Данные вымышлены\n- Никакие команды не выполнялись\n\n```python\ndef example():\n    return "Демонстрация"\n```\n\nПотоковый пример завершён.';
function finishStream(status) {
  if (!state.demoStreamRunning) return;
  clearInterval(streamTimer);
  streamTimer = null;
  state.demoStreamRunning = false;
  if (activeStream) activeStream.status = status;
  activeStream = null;
  if (state.page === "chat") renderContent();
}
function startStream() {
  if (state.demoStreamRunning)
    finishStream("Остановлено перед новой попыткой · демо");
  state.search = "";
  state.demoAttempt++;
  const item = {
    role: "assistant",
    text: "",
    thinking: "Вымышленный пример размышления. Никакая модель не запускалась.",
    activity: [
      {
        title: "Пример вызова инструмента",
        time: "демо",
        items: [
          "Прочитать demo/example.py · не выполнялось",
          "Подтверждение · пример",
        ],
      },
    ],
    status: "Генерация · демо",
    attempt: state.demoAttempt,
  };
  state.messages.push(item);
  activeStream = item;
  state.demoStreamRunning = true;
  navigate("chat");
  document.getElementById("message-list")?.scrollTo({ top: 1e9 });
  let position = 0;
  streamTimer = setInterval(() => {
    position = Math.min(position + 5, streamSample.length);
    item.text = streamSample.slice(0, position);
    const index = state.messages.indexOf(item);
    if (index < 0) {
      finishStream("Остановлено · демо");
      return;
    }
    const target = document.querySelector(
      `[data-message="${index}"] .message-text`,
    );
    if (target) target.innerHTML = renderMessageText(item.text);
    if (position >= streamSample.length) finishStream("Завершено · демо");
  }, 70);
}
function startTask() {
  clearInterval(taskTimer);
  state.demoTask = { status: "Выполняется · демо", progress: 0 };
  if (state.page === "tasks") renderContent();
  taskTimer = setInterval(() => {
    state.demoTask.progress = Math.min(100, state.demoTask.progress + 2);
    if (state.demoTask.progress === 100) {
      clearInterval(taskTimer);
      taskTimer = null;
      state.demoTask.status = "Завершена · демо";
    }
    if (state.page === "tasks") {
      const progress = document.querySelector("#content progress");
      const status = document.querySelector('#content [role="status"]');
      if (progress) progress.value = state.demoTask.progress;
      if (status)
        status.textContent = `${state.demoTask.status} · ${state.demoTask.progress}%`;
    }
  }, 500);
}
function showWizard() {
  document.getElementById("modal-root").innerHTML = wizard();
  document.querySelector('[data-action="close-modal"]')?.focus();
}
function addAttachments(files) {
  for (const file of files)
    state.attachments.push(file.name || "изображение из буфера");
  renderContent();
  notice("Только имена для демонстрации; файлы не загружаются");
}
function addMessage() {
  const field = document.getElementById("prompt");
  const value = field?.value.trim();
  if (!value) return;
  state.messages.push({ role: "user", text: value });
  state.settings.drafts[state.chatId] = "";
  state.attachments = [];
  saveSettings();
  renderContent();
  document.getElementById("message-list")?.scrollTo({ top: 1e9 });
  notice("Добавлено только в демо-чат. Запрос модели не отправлен.");
}
function updateSetting(field) {
  const key = field.dataset.setting;
  if (!(key in defaults)) return;
  state.settings[key] =
    field.type === "checkbox"
      ? field.checked
      : field.type === "range"
        ? Number(field.value)
        : field.value;
  if (key === "resourceInterval") { state.settings[key] = Number(field.value); resetResourceTimer(); }
  applySettings();
  if (key === "footerVisible") { const footer = app.querySelector('.footer'); if (footer) footer.hidden = !field.checked; }
  if (!saveSettings()) notice("Браузер не разрешил сохранить настройки");
  if (key === "mode") renderPanel();
  const output = document.getElementById(`${key}-value`);
  if (output)
    output.textContent = field.value + (key === "scale" ? "%" : " px");
}

document.addEventListener("click", async (event) => {
  const historyButton = desktopLive && event.target.closest('[data-history-action],#live-history-new');
  if (historyButton) {
    const action = historyButton.dataset.historyAction;
    const sid = historyButton.dataset.sessionId;
    let fields = {session_id:sid}, operation = action;
    if (historyButton.id === 'live-history-new') { operation = 'create_history'; fields = {}; }
    else if (action === 'open') operation = 'select';
    else if (action === 'rename') {
      const title = window.prompt('Название чата (до 120 символов)', historyButton.dataset.title || '');
      if (title === null) return;
      if (!title.trim() || title.trim().length > 120) { notice('Введите название длиной до 120 символов.'); return; }
      fields.title = title;
    } else if (action === 'delete' && !window.confirm('Удалить запись чата? Файлы рабочей папки сохранятся.')) return;
    historyButton.disabled = true;
    try {
      await mutateLiveSession(operation, fields);
      if (operation === 'select' || operation === 'create_history') navigate('chat');
      else if (state.page === 'history') await mountLiveHistory();
    } catch (error) { notice(`Не выполнено: ${error.message}`); }
    finally { historyButton.disabled = false; }
    return;
  }
  const settingsTab = desktopLive && event.target.closest('[data-settings-tab]');
  if (settingsTab) {
    state.settings.settingsTab = settingsTab.dataset.settingsTab;
    saveSettings();
    document.querySelectorAll('[data-settings-tab]').forEach(node => node.setAttribute('aria-selected', String(node === settingsTab)));
    document.querySelectorAll('[data-settings-pane]').forEach(node => { node.hidden = node.dataset.settingsPane !== state.settings.settingsTab; });
    return;
  }
  if (desktopLive && event.target.closest('#live-chat-open-folder')) {
    const button = event.target.closest('#live-chat-open-folder');
    const status = document.getElementById('live-chat-path-status');
    const open = window.pywebview?.api?.open_chat_workspace;
    if (typeof open !== 'function') {
      if (status) status.textContent = 'Открытие Проводника доступно в окне Desktop для активного чата.';
      return;
    }
    button.disabled = true;
    try {
      const result = await open(button.dataset.sessionId || '');
      if (status) status.textContent = result?.message || (result?.ok ? 'Папка открыта.' : 'Не удалось открыть папку.');
    } catch (_) { if (status) status.textContent = 'Не удалось открыть папку текущего чата.'; }
    finally { if (button.isConnected) button.disabled = false; }
    return;
  }
  if (desktopLive && event.target.closest('#live-chat-copy-path')) {
    const path = document.getElementById('live-chat-workspace-path')?.textContent || '';
    const status = document.getElementById('live-chat-path-status');
    try {
      try { await navigator.clipboard.writeText(path); }
      catch (_) {
        const helper = document.createElement('textarea'); helper.value = path;
        helper.setAttribute('readonly', ''); helper.style.position = 'fixed'; helper.style.opacity = '0';
        document.body.append(helper); helper.select();
        const copied = document.execCommand('copy'); helper.remove();
        if (!copied) throw new Error('clipboard');
      }
      if (status) status.textContent = 'Полный путь скопирован.';
    } catch (_) { if (status) status.textContent = 'Буфер обмена недоступен; полный путь можно выделить и скопировать вручную.'; }
    return;
  }
  if (desktopLive && event.target.closest('#live-translate-clear')) {
    if (translationInFlight || liveTelemetry().translationPending) return;
    translatorDraftText = ''; translatorDraftContext = ''; translatorResult = ''; translatorMessage = '';
    const form = document.getElementById('live-translator'); form?.reset(); syncLiveTranslatorUi();
    document.getElementById('live-translate-text')?.focus(); return;
  }
  if (desktopLive && event.target.closest('#live-translate-copy')) {
    try { await navigator.clipboard.writeText(translatorResult); notice('Перевод скопирован.'); }
    catch (_) { notice('Буфер обмена недоступен.'); }
    return;
  }
  if (desktopLive && event.target.closest('#live-files-refresh')) {
    event.preventDefault(); await mountLiveWorkspaceFiles(true); return;
  }
  const workspaceFileButton = desktopLive && event.target.closest('[data-workspace-file-path]');
  if (workspaceFileButton) { await previewWorkspaceFile(workspaceFileButton); return; }
  if (desktopLive && event.target.closest('.footer > span:nth-child(2)')) {
    state.rightTab = 'resources';
    rememberPanels();
    if (!state.settings.rightOpen) togglePanel('right');
    renderPanel();
    return;
  }
  const page = event.target.closest("[data-page]");
  if (page) {
    navigate(page.dataset.page);
    return;
  }
  const tab = event.target.closest("[data-tab]");
  if (tab) {
    state.rightTab = tab.dataset.tab;
    rememberPanels();
    renderPanel();
    return;
  }
  const button = event.target.closest("[data-action]");
  if (!button) return;
  const action = button.dataset.action;
  if (action === "start-demo-stream" || action === "retry-demo") startStream();
  else if (action === "stop-demo-stream")
    finishStream("Остановлено пользователем · демо");
  else if (action === "break-demo-stream")
    finishStream("Соединение оборвано · демо, повтор только вручную");
  else if (action === "start-demo-task") startTask();
  else if (action === "stop-demo-task") {
    if (taskTimer) {
      clearInterval(taskTimer);
      taskTimer = null;
      state.demoTask.status = "Остановлена · демо";
      renderContent();
    }
  } else if (action === "preview-modules") {
    state.demoModuleStates = Object.fromEntries(
      modules.map((m) => [
        m.id,
        state.demoModules.includes(m.id) ? "active" : "absent",
      ]),
    );
    state.modulePreview = true;
    if (!saveDemoModules())
      notice("Браузер не разрешил сохранить состояние модулей");
    renderShell();
    notice("Предпросмотр меню: установка модулей не выполнялась");
  } else if (action === "reset-module-preview") {
    state.modulePreview = false;
    saveDemoModules();
    renderShell();
  } else if (action === "toggle-left") togglePanel("left");
  else if (action === "toggle-right") togglePanel("right");
  else if (action === "wizard") {
    state.wizardStep = 0;
    showWizard();
  } else if (action === "close-modal") closeModal();
  else if (action === "wizard-back") {
    state.wizardStep = Math.max(0, state.wizardStep - 1);
    showWizard();
  } else if (action === "wizard-next" || action === "wizard-skip") {
    const field = document.getElementById("wizard-path");
    if (field) state.wizardValues.path = field.value;
    if (state.wizardStep === wizardCount - 1) closeModal();
    else {
      state.wizardStep++;
      showWizard();
    }
  } else if (action === "load-demo") {
    finishStream("Остановлено · демо");
    state.messages = structuredClone(demoMessages);
    state.chatId = "demo";
    state.search = "";
    navigate("chat");
  } else if (action === "new-chat" && desktopLive) {
    navigate("chat");
    await newLiveChat();
  } else if (action === "new-chat") {
    finishStream("Остановлено · демо");
    state.chatId = "new-demo";
    state.messages = [];
    state.search = "";
    state.attachments = [];
    navigate("chat");
  } else if (action === "unavailable")
    notice("Функция не подключена на этапе A");
  else if (action === "jump-bottom")
    document.getElementById("message-list")?.scrollTo({
      top: 1e9,
      behavior: state.settings.reducedMotion ? "instant" : "smooth",
    });
  else if (action === "reset-settings") {
    state.settings = { ...defaults, drafts: {} };
    resetDemoModules();
    applySettings();
    saveSettings();
    renderShell();
    notice("Настройки макета сброшены");
  } else if (action === "remove-attachment") {
    state.attachments.splice(Number(button.dataset.index), 1);
    renderContent();
  } else if (action === "preview-file") {
    state.previewFile = Number(button.dataset.index);
    state.rightTab = "preview";
    renderPanel();
    const f = demoFiles[state.previewFile];
    document.getElementById("file-preview").innerHTML =
      `<strong>${escapeHtml(f.name)}</strong><pre>${escapeHtml(f.text)}</pre><button class="button-quiet" data-action="copy-file">Копировать</button>`;
  } else if (action === "permission-demo")
    modal({
      title: "Пример подтверждения",
      body: '<p>Агент запрашивает разрешение на демонстрационную операцию. Никакая команда не выполняется.</p><pre class="diff-view">python demo/example.py</pre>',
      actions:
        '<button class="button-secondary" data-action="close-modal">Отклонить</button> <button class="button-primary" data-action="close-modal">Разрешить · демо</button>',
    });
  else if (action === "edit-message") {
    const index = Number(button.dataset.index);
    const message = state.messages[index];
    if (message?.role === "user") {
      modal({
        title: "Изменить сообщение · демо",
        body: `<p>Последующие сообщения в демонстрационном диалоге будут удалены; реальная история не изменяется.</p><textarea id="edit-message-text" class="field edit-field">${escapeHtml(message.text)}</textarea>`,
        actions: `<button class="button-secondary" data-action="close-modal">Отмена</button> <button class="button-primary" data-action="save-edit" data-index="${index}">Сохранить · демо</button>`,
      });
    }
  } else if (action === "save-edit") {
    const index = Number(button.dataset.index);
    const text = document.getElementById("edit-message-text")?.value.trim();
    if (text && state.messages[index]?.role === "user") {
      state.messages[index].text = text;
      state.messages.splice(index + 1);
      closeModal();
      renderContent();
      notice("Изменено только в демо-чате");
    }
  } else if (action === "fullscreen") {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await document.documentElement.requestFullscreen();
    } catch {
      notice("Полный экран недоступен в этом окружении");
    }
  } else if (["copy-message", "copy-code", "copy-file"].includes(action)) {
    const text =
      action === "copy-message"
        ? state.messages[Number(button.dataset.index)]?.text
        : action === "copy-file"
          ? demoFiles[state.previewFile]?.text
          : button.closest(".code-block")?.querySelector("code")?.textContent;
    try {
      await navigator.clipboard.writeText(text || "");
      notice("Скопировано");
    } catch {
      notice("Буфер обмена недоступен в этом окружении");
    }
  }
});
document.addEventListener("submit", (event) => {
  if (event.target.id === "composer") {
    event.preventDefault();
    addMessage();
  }
});
document.addEventListener("input", (event) => {
  const el = event.target;
  const rangeKey = el.dataset.numberRange;
  const box = el.closest('[data-number-setting]');
  if (box && (rangeKey || el.type === 'number')) {
    const number = box.querySelector('input[type=number]');
    const range = box.querySelector('input[type=range]');
    if (rangeKey) number.value = range.value;
    else if (number.value !== '' && number.validity.valid) range.value = number.value;
    box.querySelector('.control-source').textContent = number.value === '' ? 'Значение сервера' : '';
  }
  if (el.dataset.setting) updateSetting(el);
  if (el.dataset.metric && Object.hasOwn(state.settings.resourceMetrics, el.dataset.metric)) {
    state.settings.resourceMetrics[el.dataset.metric] = el.checked; saveSettings();
    window.dispatchEvent(new Event('b2-telemetry'));
  }
  if (el.id === "prompt") {
    state.settings.drafts[state.chatId] = el.value;
    saveSettings();
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 180) + "px";
  }
  if (el.id === "chat-search") {
    state.search = el.value;
    const pos = el.selectionStart;
    renderContent();
    const field = document.getElementById("chat-search");
    field.focus();
    field.setSelectionRange(pos, pos);
  }
  if (el.id === "file-search")
    document
      .querySelectorAll("#demo-files .file-row")
      .forEach(
        (row) =>
          (row.hidden = !row.textContent
            .toLowerCase()
            .includes(el.value.toLowerCase())),
      );
  if (el.id === 'live-files-search')
    document.querySelectorAll('#live-files-list [data-workspace-file-path]').forEach(row => {
      row.hidden = !row.textContent.toLowerCase().includes(el.value.toLowerCase());
    });
  if (el.id === 'live-translate-text' || el.id === 'live-translate-context') {
    if (el.id === 'live-translate-text') translatorDraftText = el.value;
    else translatorDraftContext = el.value;
    translatorResult = ''; translatorMessage = '';
    const wrap = document.getElementById('live-translate-result-wrap'); if (wrap) wrap.hidden = true;
    syncLiveTranslatorUi();
  }
  if (el.id === 'live-voice-transcript') { liveVoiceTranscript = el.value; syncLiveVoiceUi(); }
  if (el.id === 'live-voice-text') syncLiveVoiceUi();
  if (el.id === "model-search" || el.id === "history-search")
    document
      .querySelectorAll("tbody tr")
      .forEach(
        (row) =>
          (row.hidden = !row.textContent
            .toLowerCase()
            .includes(el.value.toLowerCase())),
      );
});
document.addEventListener("change", (event) => {
  if (event.target.id === "module-project") {
    if (demoProjects.some((project) => project.id === event.target.value))
      state.demoProject = event.target.value;
    saveDemoModules();
    renderShell();
    return;
  }
  if (event.target.dataset.moduleStatus) {
    const id = event.target.dataset.moduleStatus;
    if (
      modules.some((m) => m.id === id) &&
      moduleStates.includes(event.target.value)
    )
      state.demoModuleStates[id] = event.target.value;
    saveDemoModules();
    renderShell();
    return;
  }
  if (event.target.dataset.projectModule) {
    const id = event.target.dataset.projectModule;
    if (state.demoModuleStates[id] === "active")
      state.demoProjects[state.demoProject][id] = event.target.checked;
    saveDemoModules();
    renderShell();
    return;
  }
  if (event.target.dataset.modulePermission) {
    const id = event.target.dataset.modulePermission;
    if (
      modules.some((m) => m.id === id) &&
      ["ask", "allow", "deny"].includes(event.target.value)
    )
      state.demoPermissions[id] = event.target.value;
    saveDemoModules();
    renderContent();
    return;
  }
  if (event.target.id === "module-profile") {
    const profile = profiles[event.target.value];
    state.demoProfile = event.target.value;
    if (profile?.ids) state.demoModules = [...profile.ids];
    saveDemoModules();
    if (state.page === "modules") renderContent();
    if (document.getElementById("wizard-title")) showWizard();
    return;
  }
  if (event.target.dataset.demoModule) {
    state.demoProfile = "custom";
    const profileSelect = document.getElementById("module-profile");
    if (profileSelect) profileSelect.value = "custom";
    const id = event.target.dataset.demoModule;
    if (!modules.some((m) => m.id === id)) return;
    state.demoModules = state.demoModules.filter((value) => value !== id);
    if (event.target.checked) state.demoModules.push(id);
    saveDemoModules();
    return;
  }
  if (event.target.dataset.setting) updateSetting(event.target);
  if (event.target.id === "file-input") addAttachments(event.target.files);
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeModal();
  if (desktopLive && (event.ctrlKey || event.metaKey) && event.key === 'Enter' &&
      event.target instanceof Element && event.target.matches('#live-translate-text,#live-translate-context')) {
    event.preventDefault(); document.getElementById('live-translator')?.requestSubmit(); return;
  }
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "n") {
    event.preventDefault();
    if (desktopLive) {
      navigate("chat");
      void newLiveChat();
    } else {
      finishStream("Остановлено · демо");
      state.messages = [];
      state.chatId = "new-demo";
      navigate("chat");
    }
  }
  if (
    event.target.id === "prompt" &&
    event.key === "Enter" &&
    !event.shiftKey &&
    state.settings.enterSends &&
    !event.isComposing
  ) {
    event.preventDefault();
    addMessage();
  }
});
document.addEventListener("dragover", (event) => {
  if (event.target.closest(".composer-wrap")) event.preventDefault();
});
document.addEventListener("drop", (event) => {
  if (!event.target.closest(".composer-wrap") || desktopLive) return;
  event.preventDefault();
  addAttachments(event.dataTransfer.files);
});
document.addEventListener("paste", (event) => {
  if (event.target.id === "prompt") {
    const files = [...(event.clipboardData?.files || [])];
    if (files.length) {
      event.preventDefault();
      addAttachments(files);
    }
  }
});
if (desktopLive) restorePanels('chat');
renderShell();
if (desktopLive) void refreshDictionaryStatus();

document.addEventListener('submit', async event => {
  const form = event.target;
  if (!desktopLive || form.id !== 'live-translator') return;
  event.preventDefault();
  const text = String(form.elements.text.value || '').trim();
  const context = String(form.elements.context.value || '').trim();
  translatorDraftText = form.elements.text.value;
  translatorDraftContext = form.elements.context.value;
  if (!text || translationInFlight) return;
  translatorResult = ''; translatorMessage = '';
  translationInFlight = true; syncLiveTranslatorUi();
  try {
    const response = await translateLive(text, context);
    translatorResult = typeof response?.translation === 'string' ? response.translation : '';
    translatorMessage = translatorResult ? 'Готово. Перевод выполнен локальной моделью.' : 'Локальная модель не вернула перевод.';
  } catch (error) {
    translatorMessage = error?.message || 'Не удалось выполнить локальный перевод.';
  } finally {
    translationInFlight = false; syncLiveTranslatorUi();
  }
});

document.addEventListener('click', async event => {
  if (!desktopLive) return;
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
  if (!desktopLive || event.target.id !== 'live-voice-speaker') return;
  try { localStorage.setItem('ai-lokai-desktop-voice-speaker', event.target.value); } catch (_) { /* optional preference */ }
});

document.addEventListener('submit', async event => {
  if (!desktopLive || event.target.id !== 'live-voice-tts') return;
  event.preventDefault();
  await synthesizeLiveVoiceText(String(event.target.elements.text.value || '').trim());
});

document.addEventListener('input', event => {
  if (desktopLive && event.target.id === 'live-blender-executable')
    event.target.dataset.userEdited = '1';
});

document.addEventListener('change', event => {
  if (!desktopLive) return;
  if (event.target.id === 'live-blender-action') syncLiveBlenderFields();
  if (event.target.id === 'live-blender-confirm-ack') updateLiveBlenderControls();
});

document.addEventListener('submit', async event => {
  const form = event.target;
  if (!desktopLive || form.id !== 'live-blender-executable-form') return;
  event.preventDefault();
  const sessionId = liveBlenderSessionId();
  const path = String(form.elements.path.value || '').trim();
  if (!sessionId || !path) { notice('Выберите файл blender.exe и дождитесь загрузки текущего чата.'); return; }
  if (!window.confirm(`Сохранить этот путь только в настройках Desktop?\n\n${path}\n\nФайл не будет запущен.`)) return;
  const button = document.getElementById('live-blender-executable-save');
  if (button) button.disabled = true;
  try {
    await setLiveBlenderExecutable(sessionId, path);
    form.elements.path.dataset.userEdited = '';
    await refreshLiveBlenderStatus();
  } catch (error) {
    const target = document.getElementById('live-blender-status');
    if (target?.isConnected) target.textContent = error?.message || 'Не удалось сохранить путь Blender.';
  } finally { updateLiveBlenderControls(); }
});

document.addEventListener('submit', event => {
  const form = event.target;
  if (!desktopLive || form.id !== 'live-blender-action-form') return;
  event.preventDefault();
  if (liveBlenderActionInFlight) return;
  try {
    const args = collectLiveBlenderArgs();
    const sessionId = liveBlenderSessionId();
    if (!sessionId) throw new Error('Текущий чат ещё не загружен.');
    const status = window.currentLiveBlenderStatus;
    if (!status?.component_available) throw new Error('Поддержка Blender не установлена или отключена для этого чата/проекта.');
    if (status.busy || liveTelemetry().snapshot?.active || liveTelemetry().snapshot?.state?.translation_busy
        || liveTelemetry().snapshot?.state?.voice_busy) throw new Error('Сначала дождитесь завершения текущей операции.');
    if (liveBlenderActionNeedsExecutable(args.action) && !(status.configured && status.executable_exists))
      throw new Error('Выберите и сохраните существующий blender.exe перед этим действием.');
    if (!showLiveBlenderConfirmation('start', sessionId, args))
      throw new Error('Диалог подтверждения уже открыт.');
  } catch (error) {
    const job = document.getElementById('live-blender-job');
    if (job) job.textContent = error?.message || 'Не удалось подготовить подтверждение.';
  }
});

document.addEventListener('click', async event => {
  if (!desktopLive) return;
  const button = event.target.closest('#live-blender-executable-browse,#live-blender-executable-clear,#live-blender-refresh,#live-blender-stop,#live-blender-confirm-accept,#live-blender-confirm-cancel');
  if (!button) return;
  if (button.id === 'live-blender-confirm-accept') { await confirmLiveBlenderAction(); return; }
  if (button.id === 'live-blender-confirm-cancel') {
    liveBlenderPendingConfirmation = null;
    document.getElementById('live-blender-confirm')?.close();
    return;
  }
  if (button.id === 'live-blender-refresh') { button.disabled = true; try { await refreshLiveBlenderStatus(); } finally { if (button.isConnected) button.disabled = false; } return; }
  if (button.id === 'live-blender-executable-browse') {
    const note = document.getElementById('live-blender-status');
    const input = document.getElementById('live-blender-executable');
    const bridge = window.pywebview?.api?.choose_blender_executable;
    if (typeof bridge !== 'function') {
      if (note) note.textContent = 'Нативный выбор файла доступен в Desktop; в браузере введите абсолютный путь вручную.';
      input?.focus();
      return;
    }
    button.disabled = true;
    try {
      const chosen = await bridge();
      if (chosen && input) { input.value = chosen; input.dataset.userEdited = '1'; }
      if (note) note.textContent = chosen ? 'Файл выбран, но не запущен. Нажмите «Сохранить путь» отдельно.' : 'Выбор отменён; сохранённый путь не изменён.';
    } catch (_) { if (note) note.textContent = 'Нативный диалог недоступен; введите абсолютный путь вручную.'; }
    finally { if (button.isConnected) button.disabled = false; }
    return;
  }
  if (button.id === 'live-blender-executable-clear') {
    const sessionId = liveBlenderSessionId();
    if (!sessionId) return;
    if (!window.confirm('Сбросить только сохранённый путь Blender? Это не удалит файлы и не завершит Blender.')) return;
    button.disabled = true;
    try {
      await setLiveBlenderExecutable(sessionId, '');
      const input = document.getElementById('live-blender-executable');
      if (input) { input.value = ''; input.dataset.userEdited = ''; }
      await refreshLiveBlenderStatus();
    }
    catch (error) { const note = document.getElementById('live-blender-status'); if (note) note.textContent = error?.message || 'Не удалось сбросить путь.'; }
    finally { updateLiveBlenderControls(); }
    return;
  }
  if (button.id === 'live-blender-stop') {
    const sessionId = liveBlenderSessionId();
    const job = window.currentLiveBlenderStatus?.job;
    if (!sessionId || !job || job.status !== 'running') return;
    if (!showLiveBlenderConfirmation('stop', sessionId, null, job.id))
      notice('Диалог подтверждения уже открыт.');
  }
});

document.addEventListener('cancel', event => {
  if (event.target.id === 'live-blender-confirm') liveBlenderPendingConfirmation = null;
});

document.addEventListener('submit', async event => {
  const form = event.target;
  if (!desktopLive || form.id !== 'live-local-directory-form') return;
  event.preventDefault();
  const input = form.elements.path;
  const button = document.getElementById('live-local-directory-save');
  const note = document.getElementById('live-local-directory-note');
  button.disabled = true;
  try {
    const saved = await setLiveModelDirectory(String(input.value || '').trim());
    if (!saved.ok) throw new Error(saved.error?.message || 'Не удалось выбрать папку.');
    if (note?.isConnected) note.textContent = `Выбрана папка ${saved.models_directory}. GGUF не копировались; исходная установка не изменена.`;
    await mountLiveLocalModels();
  } catch (error) {
    if (note?.isConnected) note.textContent = error?.message || 'Папка не сохранена. Укажите существующий абсолютный путь.';
  } finally { if (button?.isConnected) button.disabled = false; }
});

document.addEventListener('submit', async event => {
  const form = event.target;
  if (!desktopLive || form.id !== 'live-local-plan-form') return;
  event.preventDefault();
  const model = String(form.elements.model.value || '');
  const contextTokens = Number(form.elements.context_tokens.value);
  const button = document.getElementById('live-local-start-submit');
  const output = document.getElementById('live-local-plan-result');
  if (!model || !Number.isInteger(contextTokens) || contextTokens < 512 || contextTokens > 32768 || contextTokens % 256) {
    if (output) output.textContent = 'Выберите GGUF и контекст, кратный 256, от 512 до 32768 токенов.';
    return;
  }
  const numberFields = ['threads', 'batch_size', 'smartcache_slots'];
  if (numberFields.some(key => !Number.isInteger(Number(form.elements[key].value)))) {
    if (output) output.textContent = 'Проверьте целочисленные параметры запуска.';
    return;
  }
  const manualLayers = Number(form.elements.gpu_layers.value);
  if (!form.elements.gpu_auto.checked && (!Number.isInteger(manualLayers) || manualLayers < 0 || manualLayers > 99)) {
    if (output) output.textContent = 'GPU offload должен быть от 0 до 99 слоёв.';
    return;
  }
  const options = {
    context_tokens:contextTokens,
    gpu_layers:form.elements.gpu_auto.checked ? 'auto' : manualLayers,
    gpu_backend:form.elements.gpu_backend.value,
    threads:Number(form.elements.threads.value),
    batch_size:Number(form.elements.batch_size.value),
    kv_quant:Number(form.elements.kv_quant.value),
    smartcache_slots:Number(form.elements.smartcache_slots.value),
    flash_attention:form.elements.flash_attention.checked,
    mmproj_enabled:form.elements.mmproj_enabled.checked,
    jinja_mode:form.elements.jinja_mode.value,
    executable_path:String(form.elements.executable_path.value || '').trim(),
  };
  if (button) button.disabled = true;
  if (output) output.textContent = 'Запуск выполняется только после явного выбора; ожидание API KoboldCpp…';
  try {
    const response = await startLiveLocalModel(model, options);
    if (!response.ok) throw new Error(response.error?.message || 'Не удалось запустить модель.');
    if (output?.isConnected) output.textContent = `${response.message || 'Запуск начат.'}${response.warnings?.length ? ' ' + response.warnings.join(' ') : ''}`;
    await refreshLocalModelServerStatus();
  } catch (error) {
    if (output?.isConnected) output.textContent = error?.message || 'Не удалось запустить выбранную модель.';
    await refreshLocalModelServerStatus();
  } finally {
    if (button?.isConnected) button.disabled = true;
  }
});

document.addEventListener('click', async event => {
  if (!desktopLive) return;
  const button = event.target.closest('#live-local-plan-submit,#live-local-directory-browse,#live-local-server-refresh,#live-local-server-stop');
  if (!button) return;
  if (button.id === 'live-local-plan-submit') {
    const form = document.getElementById('live-local-plan-form');
    const model = String(form?.elements.model.value || '');
    const contextTokens = Number(form?.elements.context_tokens.value);
    const output = document.getElementById('live-local-plan-result');
    if (!model || !Number.isInteger(contextTokens) || contextTokens < 512 || contextTokens > 32768 || contextTokens % 256) {
      if (output) output.textContent = 'Выберите GGUF и контекст, кратный 256, от 512 до 32768 токенов.';
      return;
    }
    button.disabled = true;
    if (output) output.textContent = 'Чтение метаданных GGUF и оценка доступной памяти…';
    try {
      const response = await planLiveLocalModel(model, contextTokens);
      if (!response.ok) throw new Error(response.error?.message || 'Не удалось рассчитать память.');
      renderLocalModelPlan(output, response);
      const layers = document.getElementById('live-local-gpu-layers');
      if (layers && Number.isInteger(response.plan?.gpu_layers_auto)) layers.value = String(response.plan.gpu_layers_auto);
    } catch (error) {
      if (output?.isConnected) output.textContent = error?.message || 'Не удалось оценить размещение модели.';
    } finally { if (button?.isConnected) button.disabled = !document.getElementById('live-local-model-select')?.value; }
    return;
  }
  if (button.id === 'live-local-directory-browse') {
    const input = document.getElementById('live-local-model-directory');
    const note = document.getElementById('live-local-directory-note');
    const bridge = window.pywebview?.api?.choose_model_directory;
    if (typeof bridge !== 'function') {
      if (note) note.textContent = 'В обычном браузере введите абсолютный путь вручную. Нативный выбор папки доступен в окне Desktop.';
      input?.focus();
      return;
    }
    button.disabled = true;
    try {
      const chosen = await bridge();
      if (chosen && input) { input.value = chosen; if (note) note.textContent = 'Папка выбрана. Нажмите «Использовать эту папку»; файлы не копируются.'; }
      else if (note) note.textContent = 'Выбор отменён; сохранённая папка не менялась.';
    } catch (_) { if (note) note.textContent = 'Нативный диалог недоступен; введите абсолютный путь вручную.'; }
    finally { if (button.isConnected) button.disabled = false; }
    return;
  }
  button.disabled = true;
  try {
    if (button.id === 'live-local-server-stop') {
      const stopped = await stopLiveLocalModel();
      if (!stopped.ok) throw new Error(stopped.error?.message || 'Внешний сервер не остановлен.');
      const output = document.getElementById('live-local-plan-result');
      if (output) output.textContent = stopped.message;
      await refreshLocalProvider();
    }
    await refreshLocalModelServerStatus();
  } catch (error) {
    const target = document.getElementById('live-local-server-status');
    if (target?.isConnected) target.textContent = error?.message || 'Операция управления моделью не выполнена.';
  } finally { if (button.isConnected) button.disabled = false; }
});

document.addEventListener('change', event => {
  if (!desktopLive || event.target.id !== 'live-local-gpu-auto') return;
  const manual = document.getElementById('live-local-gpu-layers');
  if (manual) manual.disabled = event.target.checked;
});
document.addEventListener('input', event => {
  if (!desktopLive || event.target.id !== 'live-local-executable') return;
  const start = document.getElementById('live-local-start-submit');
  const status = window.currentLocalModelServerStatus;
  const selected = document.getElementById('live-local-model-select')?.value;
  if (start && status?.state === 'stopped' && selected)
    start.disabled = !(status.executable_available || event.target.value.trim());
});

document.addEventListener('submit', async event => {
  if (!desktopLive || event.target.id !== 'b2-limit') return;
  event.preventDefault();
  const text = document.getElementById('b2-limit-value').value.trim();
  const value = text === '' ? null : Number(text);
  if (value !== null && (!Number.isInteger(value) || value < 1 || value > 131072)) { notice('Введите число от 1 до 131072.'); return; }
  try { await setGenerationLimit(value); notice('Лимит сохранён для следующих запросов.'); }
  catch (_) { notice('Не удалось сохранить лимит. Дождитесь завершения генерации.'); }
});

document.addEventListener('keydown', event => {
  if (desktopLive && event.target.matches('.footer > span:nth-child(2)') && ['Enter',' '].includes(event.key)) {
    event.preventDefault(); event.target.click();
  }
});

document.addEventListener('keydown', event => {
  if (!desktopLive || event.target.id !== 'b1-prompt' || event.key !== 'Enter' || event.isComposing) return;
  if ((state.settings.enterSends && !event.shiftKey && !event.ctrlKey) || (!state.settings.enterSends && event.ctrlKey)) {
    event.preventDefault(); document.getElementById('b1-composer')?.requestSubmit();
  }
});
document.addEventListener('click', async event => {
  if (event.target.id !== 'live-refresh') return;
  const button = event.target; button.disabled = true;
  try { await refreshLocalProvider(); if (state.page === 'settings') renderContent(); } finally { button.disabled = false; }
});
document.addEventListener('submit', async event => {
  if (!desktopLive || event.target.id !== 'live-default-chat-mode') return;
  event.preventDefault();
  const form = event.target, button = form.querySelector('[type=submit]');
  button.disabled = true;
  try { await setDefaultLiveInteractionMode(new FormData(form).get('mode')); }
  catch (error) { window.alert(error.message || 'Не удалось сохранить режим.'); }
  finally { button.disabled = false; }
});
document.addEventListener('submit', async event => {
  if (!desktopLive || !['live-generation','live-connection','live-components','live-workspace'].includes(event.target.id)) return;
  event.preventDefault(); const form = event.target, submit = form.querySelector('[type=submit]'); submit.disabled = true;
  try {
    if (form.id === 'live-connection') await saveLocalConnection(form.elements.base_url.value, form.elements.model.value);
    else if (form.id === 'live-workspace') await saveWorkspaceRoot(form.elements.root.value);
    else if (form.id === 'live-components') await saveSessionComponents(['coding','web','vision','blender'].filter(k => !form.elements[k].checked));
    else {
      const options = {};
      for (const key of ['max_tokens','temperature','top_p','top_k','repetition_penalty']) options[key] = form.elements[key].value === '' ? null : Number(form.elements[key].value);
      options.stream = form.elements.stream.checked; await saveGenerationOptions(options);
    }
    notice('Настройки сохранены'); if (state.page === 'settings') renderContent();
  } catch (error) { notice(`Не сохранено: ${error.message}`); }
  finally { submit.disabled = false; }
});

document.addEventListener('click', async event => {
  if (event.target.id !== 'live-workspace-default') return;
  event.target.disabled = true;
  try { await saveWorkspaceRoot(''); notice('Папка для новых чатов сохранена'); if (state.page === 'settings') renderContent(); }
  catch (error) { notice(`Не сохранено: ${error.message}`); event.target.disabled = false; }
});

document.addEventListener('submit', async event => {
  const form = event.target;
  if (!desktopLive || form.id !== 'live-permission-restrict') return;
  event.preventDefault();
  const button = form.querySelector('[type=submit]'), status = document.getElementById('live-permission-status');
  button.disabled = true;
  try {
    await updatePermissionPolicy('add_restriction', form.elements.effect.value, form.elements.rule.value);
    if (status?.isConnected) status.textContent = 'Ограничение сохранено в постоянных правах ядра.';
    if (state.page === 'settings') renderContent();
  } catch (_) { if (status?.isConnected) status.textContent = 'Не удалось сохранить. Проверьте разрешения и целостность файла прав.'; }
  finally { button.disabled = false; }
});
document.addEventListener('click', async event => {
  const button = desktopLive && event.target.closest('[data-permission-revoke]');
  if (!button) return;
  button.disabled = true;
  try {
    await updatePermissionPolicy('revoke_allow', '', button.dataset.permissionRevoke);
    if (state.page === 'settings') renderContent();
  } catch (_) { notice('Не удалось отозвать разрешение.'); button.disabled = false; }
});

document.addEventListener('submit', async event => {
  const form = event.target;
  if (!desktopLive || !(form.id === 'live-project-create' || form.matches('.live-project-form'))) return;
  event.preventDefault();
  const disabled = Object.keys(projectComponents).filter(k => form.elements[k].checked);
  const create = form.id === 'live-project-create';
  const button = form.querySelector('[type=submit]'); button.disabled = true;
  try { await mutateLiveProject(create ? 'create_project' : 'update_project', create ? {disabled} : {project_id:form.dataset.projectId, disabled});
    notice('Политика сохранена'); if (state.page === 'projects') await mountLiveProjects();
  } catch (error) { notice(`Не сохранено: ${error.message}`); }
  finally { button.disabled = false; }
});
document.addEventListener('click', async event => {
  const button = desktopLive && event.target.closest('[data-project-assign],#live-project-unassign');
  if (!button) return;
  button.disabled = true;
  try { await mutateLiveProject('assign_project', {session_id:document.getElementById('live-projects-list').dataset.sessionId, project_id:button.dataset.projectAssign || null});
    notice('Назначение сохранено'); if (state.page === 'projects') await mountLiveProjects();
  } catch (error) { notice(`Не сохранено: ${error.message}`); }
  finally { button.disabled = false; }
});

document.addEventListener('click', async event => {
  const button = desktopLive && event.target.closest('#live-log-load,#live-diagnostics-refresh,#live-search-diagnostics-refresh,#live-context-refresh,#live-context-compact');
  if (!button) return;
  if (button.id === 'live-context-compact') {
    if (!window.confirm('Сжать историю текущего чата существующим механизмом ядра? Она будет передана настроенному локальному endpoint; если он проксирует внешний сервис, возможны передача данных и расходы. Автоповтора при неопределённом результате не будет.')) return;
    button.disabled = true;
    const status = document.getElementById('live-context-status');
    if (status) status.textContent = 'Выполняется одна явная попытка compaction…';
    try {
      const result = await compactLiveContext();
      if (result.context) renderLiveContext(result.context);
      if (status) status.textContent = result.changed ? result.status : 'Истории пока нечего сжимать; она не изменена.';
    } catch (error) {
      try {
        const context = await getLiveContext();
        renderLiveContext(context);
        if (status) status.textContent = `Попытка не подтверждена (${error.message}). Оценка обновлена; автоповтора не было. Проверьте историю перед следующей явной попыткой.`;
      } catch (_) {
        if (status) status.textContent = `Попытка не подтверждена (${error.message}). Проверьте историю вручную; автоматически повторять запрос не будем.`;
      }
    } finally { if (button.isConnected) button.disabled = false; }
    return;
  }
  button.disabled = true;
  try {
    if (button.id === 'live-diagnostics-refresh') {
      await refreshLocalProvider(); if (state.page === 'diagnostics') renderContent();
    } else if (button.id === 'live-search-diagnostics-refresh') {
      await mountLiveSearchDiagnostics();
    } else if (button.id === 'live-context-refresh') {
      await mountLiveMemory();
    } else {
      const target = document.getElementById('live-log-text'), status = document.getElementById('live-log-status');
      const port = document.getElementById('live-log-port').value;
      const response = await fetch(`/api/logs?port=${encodeURIComponent(port)}`, {cache:'no-store'});
      if (!response.ok) throw new Error('Ошибка чтения лога');
      const result = await response.json();
      if (!target.isConnected) return;
      target.textContent = result.text || '';
      status.textContent = result.exists ? `Обновлён: ${result.updated || 'неизвестно'}${result.truncated ? ' · показан только хвост до 512 КБ' : ''}` : result.text ? 'Не удалось прочитать лог.' : 'Лог отсутствует.';
    }
  } catch (_) { if (state.page === 'diagnostics') notice('Не удалось получить диагностику.'); }
  finally { if (button.isConnected) button.disabled = false; }
});

document.addEventListener('click', async event => {
  if (!desktopLive || !['live-local-refresh', 'live-local-catalog-refresh'].includes(event.target.id)) return;
  const button = event.target; button.disabled = true;
  try {
    if (button.id === 'live-local-refresh') {
      await refreshLocalProvider(); if (state.page === 'local') renderContent();
    } else {
      const status = document.getElementById('live-local-catalog-status');
      if (status) status.textContent = 'Сканирование локального каталога…';
      await mountLiveLocalModels();
    }
  } finally { if (button.isConnected) button.disabled = false; }
});

document.addEventListener('click', async event => {
  const button = desktopLive && event.target.closest('[data-skill-document]');
  if (!button) return;
  const card = button.closest('[data-skill-card]'), output = card?.querySelector('.skill-document');
  if (!output) return;
  button.disabled = true;
  try {
    const document = await getLiveSkillDocument(button.dataset.skillDocument);
    if (!output.isConnected) return;
    output.textContent = document.text + (document.truncated ? '\n\n[Показан первый фрагмент: лимит чтения 64 КиБ.]' : '');
    output.hidden = false;
  } catch (_) { if (output.isConnected) { output.textContent = 'Документ недоступен или путь не прошёл проверку.'; output.hidden = false; } }
  finally { button.disabled = false; }
});

document.addEventListener('click', async event => {
  const button = desktopLive && event.target.closest('#live-task-stop');
  if (!button) return;
  button.disabled = true;
  try { await stopLiveTurn(); button.textContent = 'Сигнал остановки отправлен…'; }
  catch (error) { notice(error.message); button.disabled = false; }
});

function renderLiveDictionaryCard() {
  const target = document.getElementById('live-modules-manager');
  if (target) { target.removeAttribute('role'); target.innerHTML = liveDictionaryCard(); }
}
async function setDictionaryEnabled(enabled) {
  dictionaryActionBusy = true; dictionaryUiMessage = 'Сохраняем состояние модуля…'; renderLiveDictionaryCard();
  try {
    liveDictionaryStatus = await setLiveDictionaryEnabled(enabled);
    dictionaryUiMessage = enabled ? 'Словарь включён. Выделите английский текст и нажмите правую кнопку мыши.' : 'Словарь выключен; контекстный пункт удалён.';
    if (!enabled) closeDictionaryMenu();
  } catch (error) {
    dictionaryUiMessage = error?.message || 'Не удалось изменить состояние словаря.';
  } finally {
    dictionaryActionBusy = false; renderLiveDictionaryCard();
  }
}
async function runDictionaryManagerAction(button) {
  if (dictionaryActionBusy) return;
  const action = button.dataset.dictionaryAction;
  if ((action === 'install' || action === 'restore') && !dictionaryConsent) return;
  if (action === 'uninstall' && !window.confirm('Удалить только файлы словарного модуля из папки данных Desktop? История чатов и рабочие папки не удаляются.')) return;
  dictionaryActionBusy = true; dictionaryUiMessage = action === 'uninstall' ? 'Удаляем данные словаря…' : 'Проверяем закреплённый источник и выполняем действие…';
  renderLiveDictionaryCard();
  try {
    if (action === 'install') liveDictionaryStatus = await installLiveDictionary(false);
    else if (action === 'restore') liveDictionaryStatus = await installLiveDictionary(true);
    else if (action === 'uninstall') liveDictionaryStatus = await uninstallLiveDictionary();
    dictionaryConsent = false;
    dictionaryUiMessage = action === 'uninstall' ? 'Словарь удалён; чаты и рабочие папки сохранены.'
      : action === 'restore' ? 'Проверенная версия восстановлена и оставлена выключенной.'
        : 'Словарь установлен и оставлен выключенным. Включите его отдельно, чтобы добавить пункт ПКМ.';
  } catch (error) {
    dictionaryUiMessage = error?.message || 'Операция со словарём не завершена.';
  } finally {
    dictionaryActionBusy = false; renderLiveDictionaryCard();
  }
}
function selectedDictionaryText(target) {
  if (target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement) {
    const start = target.selectionStart, end = target.selectionEnd;
    if (Number.isInteger(start) && Number.isInteger(end) && end > start)
      return target.value.slice(start, end).trim();
  }
  return String(window.getSelection?.() || '').trim();
}
function closeDictionaryMenu(restoreFocus = false) {
  dictionaryMenu?.remove(); dictionaryMenu = null;
  if (restoreFocus && dictionaryReturnFocus?.isConnected) dictionaryReturnFocus.focus();
}
function dictionaryDialogUi() {
  if (dictionaryDialog?.isConnected) return dictionaryDialog;
  const dialog = document.createElement('dialog'); dialog.className = 'dictionary-result-dialog';
  dialog.setAttribute('aria-labelledby', 'dictionary-result-title');
  const form = document.createElement('form'); form.method = 'dialog';
  const header = document.createElement('div'); header.className = 'dictionary-dialog-heading';
  const title = document.createElement('h2'); title.id = 'dictionary-result-title'; title.textContent = 'Офлайн-словарь';
  const close = document.createElement('button'); close.type = 'submit'; close.className = 'button-quiet'; close.textContent = 'Закрыть';
  header.append(title, close);
  const query = document.createElement('p'); query.className = 'dictionary-query';
  const status = document.createElement('p'); status.className = 'dictionary-lookup-status'; status.setAttribute('role', 'status');
  const result = document.createElement('pre'); result.className = 'dictionary-result-text'; result.tabIndex = 0;
  const attribution = document.createElement('small'); attribution.textContent = 'Источник: vzakaznikov · MIT; дополнения Ai-lokai · MIT. Поиск локальный; в историю чата не записывается.';
  const footer = document.createElement('div'); footer.className = 'dictionary-dialog-actions';
  const copy = document.createElement('button'); copy.type = 'button'; copy.className = 'button-primary'; copy.textContent = 'Копировать результат'; copy.disabled = true;
  const copyStatus = document.createElement('span'); copyStatus.setAttribute('role', 'status');
  footer.append(copy, copyStatus);
  form.append(header, query, status, result, attribution, footer); dialog.append(form);
  (document.querySelector('.desktop-shell') || document.body).append(dialog);
  dialog._dictionaryElements = {query, status, result, copy, copyStatus};
  dialog.addEventListener('close', () => {
    dictionaryReturnFocus?.focus?.(); dictionaryReturnFocus = null;
  });
  copy.addEventListener('click', async () => {
    const text = dialog._dictionaryCopyText || '';
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
    } catch (_) {
      const helper = document.createElement('textarea'); helper.value = text;
      helper.setAttribute('readonly', ''); helper.style.position = 'fixed'; helper.style.opacity = '0';
      document.body.append(helper); helper.select();
      const copied = document.execCommand('copy'); helper.remove();
      if (!copied) { copyStatus.textContent = 'Буфер обмена недоступен; выделите текст вручную.'; return; }
    }
    copyStatus.textContent = 'Результат скопирован.';
  });
  dictionaryDialog = dialog;
  return dialog;
}
async function showDictionaryLookup(query) {
  const dialog = dictionaryDialogUi(), elements = dialog._dictionaryElements;
  if (!dictionaryReturnFocus?.isConnected) dictionaryReturnFocus = document.activeElement;
  elements.query.textContent = `Выделенный текст: ${query}`;
  elements.status.textContent = 'Поиск по локальным данным…';
  elements.result.textContent = '';
  elements.copyStatus.textContent = '';
  elements.copy.disabled = true; dialog._dictionaryCopyText = '';
  if (!dialog.open) dialog.showModal();
  try {
    const response = await lookupLiveDictionary(query);
    if (!dialog.open) return;
    elements.status.textContent = response.message || 'Поиск завершён.';
    elements.result.textContent = response.copy_text || 'Совпадение не найдено.';
    dialog._dictionaryCopyText = response.copy_text || '';
    elements.copy.disabled = !dialog._dictionaryCopyText;
  } catch (_) {
    if (!dialog.open) return;
    elements.status.textContent = 'Поиск недоступен. Проверьте, что модуль установлен и включён.';
    elements.result.textContent = 'В историю чата запрос не добавлен. Попробуйте снова после проверки менеджера модулей.';
  }
}
document.addEventListener('contextmenu', event => {
  if (!desktopLive || liveDictionaryStatus?.installed !== true || liveDictionaryStatus?.enabled !== true) return;
  const selection = selectedDictionaryText(event.target);
  if (!selection || selection.length > 240 || !/[A-Za-z]/.test(selection)) return;
  event.preventDefault(); closeDictionaryMenu(); dictionarySelection = selection;
  dictionaryReturnFocus = event.target instanceof HTMLElement ? event.target : document.activeElement;
  const menu = document.createElement('div'); menu.className = 'dictionary-context-menu'; menu.setAttribute('role', 'menu');
  const item = document.createElement('button'); item.type = 'button'; item.setAttribute('role', 'menuitem');
  item.setAttribute('aria-label', 'Найти выделенный английский текст в офлайн-словаре');
  item.textContent = 'Найти в офлайн-словаре'; item.dataset.dictionaryLookup = 'true'; menu.append(item);
  const left = Math.max(8, Math.min(event.clientX, window.innerWidth - 230));
  const top = Math.max(8, Math.min(event.clientY, window.innerHeight - 64));
  menu.style.left = `${left}px`; menu.style.top = `${top}px`;
  (document.querySelector('.desktop-shell') || document.body).append(menu); dictionaryMenu = menu; item.focus();
});
document.addEventListener('click', event => {
  if (!desktopLive || !dictionaryMenu) return;
  const target = event.target instanceof Element ? event.target : null;
  const lookup = target?.closest('[data-dictionary-lookup]');
  if (lookup && dictionaryMenu.contains(lookup)) {
    event.preventDefault(); event.stopPropagation();
    const query = dictionarySelection; closeDictionaryMenu(); void showDictionaryLookup(query); return;
  }
  if (!target || !dictionaryMenu.contains(target)) closeDictionaryMenu();
}, true);
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && dictionaryMenu) { closeDictionaryMenu(true); }
});
document.addEventListener('change', event => {
  if (!desktopLive) return;
  if (event.target.matches('[data-dictionary-consent]')) {
    dictionaryConsent = event.target.checked; renderLiveDictionaryCard();
  } else if (event.target.matches('[data-dictionary-enabled]')) {
    void setDictionaryEnabled(event.target.checked);
  }
});
document.addEventListener('click', event => {
  const button = desktopLive && event.target.closest('[data-dictionary-action]');
  if (button) void runDictionaryManagerAction(button);
});
