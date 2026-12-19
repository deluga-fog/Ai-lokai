/* Pure event-derived Desktop activity helpers; no model text, DOM, or network access. */
export function activityIconId(name) {
  if (['run_command', 'run_tests'].includes(name)) return '#i-terminal';
  if (['read_image', 'read_file', 'workspace_file', 'inspect'].includes(name)) return '#i-file-view';
  if (['web_search', 'web_fetch', 'download_file'].includes(name)) return '#i-search';
  return '#i-spark';
}

export function activityToolLabel(name) {
  const labels = {
    run_command:'Команда', run_tests:'Проверка', read_image:'Просмотр изображения',
    read_file:'Чтение файла', workspace_file:'Чтение файла', inspect:'Просмотр сцены',
    web_search:'Поиск', web_fetch:'Чтение страницы', download_file:'Загрузка файла',
    write_file:'Запись файла', blender:'Blender', run_agent:'Архивный вызов субагента',
  };
  return labels[name] || String(name || 'Инструмент');
}

export function redactActivityText(value) {
  let text = String(value || '');
  // Tool args are JSON-serialized before display. A nested JSON string can
  // therefore contain escaped quotes around a credential key/value; redact
  // that form first while preserving its original escaping and valid JSON.
  const credentialFields = '(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|secret|password|passwd|authorization|cookie|private[_-]?key|credential|token)';
  text = text.replace(new RegExp(
    `((?:\\\\{0,8})["']?${credentialFields}(?:\\\\{0,8})["']?\\s*[:=]\\s*)((?:\\\\{0,8})["'])([^"']*?)(\\\\{0,8}["'])`, 'gi'),
    '$1$2[СКРЫТО]$4');
  // Tool traces are useful diagnostics, but never print likely credential values.
  return text
    .replace(/\b(Bearer|Basic)\s+[A-Za-z0-9._~+/-]+=*/gi, '$1 [СКРЫТО]')
    .replace(/(["']?(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|secret|password|passwd|authorization|cookie|private[_-]?key|credential|token)["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\s,;}\]]+)/gi, '$1"[СКРЫТО]"')
    .replace(/(--(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|secret|password|passwd|token)(?:\s+|=))(?:"[^"]*"|'[^']*'|[^\s]+)/gi, '$1[СКРЫТО]')
    .replace(/\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\b/g, '[СКРЫТО: JWT]')
    .replace(/\b(?:sk-[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9_]{12,}|github_pat_[A-Za-z0-9_]{12,}|AKIA[A-Z0-9]{16}|AIza[0-9A-Za-z_-]{20,}|xox[baprs]-[A-Za-z0-9-]{12,})\b/g, '[СКРЫТЫЙ КЛЮЧ]')
    .replace(/-----BEGIN [A-Z ]*(?:PRIVATE KEY|SECRET)[A-Z ]*-----[\s\S]*?-----END [A-Z ]*(?:PRIVATE KEY|SECRET)[A-Z ]*-----/g, '[СКРЫТЫЙ СЕКРЕТНЫЙ КЛЮЧ]');
}

export function activityStatus(raw) {
  const value = String(raw || '').toLowerCase();
  if (['done','completed','success'].includes(value)) return 'done';
  if (['error','failed'].includes(value)) return 'error';
  if (['blocked','denied'].includes(value)) return 'blocked';
  if (['stopped','cancelled','canceled','owner-cancelled'].includes(value)) return 'stopped';
  if (value === 'running') return 'running';
  return 'unknown';
}

export function activityStatusLabel(status) {
  return ({done:'Успешно', error:'Ошибка', blocked:'Заблокировано',
           stopped:'Остановлено', running:'Выполняется', unknown:'Статус неизвестен'})[status] || 'Статус неизвестен';
}

export function activityElapsed(tool) {
  const raw = tool?.elapsed ?? tool?.elapsed_seconds;
  if (typeof raw !== 'number' || !Number.isFinite(raw) || raw < 0) return '';
  return raw < 1 ? `${Math.round(raw * 1000)} мс` : `${raw.toFixed(2)} с`;
}

export function activityGroups(tools) {
  const groups = [];
  for (const tool of Array.isArray(tools) ? tools : []) {
    const name = String(tool?.name || 'Инструмент');
    const status = activityStatus(tool?.status);
    const segment = Number.isInteger(tool?.activity_segment) ? tool.activity_segment
      : Number.isInteger(tool?.group_segment) ? tool.group_segment : 0;
    const groupable = status === 'done' && tool?.confirmed !== true && tool?.approval_required !== true;
    const previous = groups.at(-1);
    if (groupable && previous?.groupable && previous.name === name && previous.segment === segment) {
      previous.items.push(tool);
    } else {
      groups.push({name, segment, groupable, items:[tool]});
    }
  }
  return groups;
}
