// Experimental local backend UI. No privileged bridge, no external resources.
const $ = (id) => document.getElementById(id);
const csrf = document.querySelector('meta[name="b1-csrf"]').content;
let session = "",
  request = "",
  cursor = 0,
  permission = "",
  polling = false,
  changing = false,
  connected = false;
const uncertainKey = "b1-uncertain-send";
async function api(action, fields = {}) {
  const response = await fetch("/api/b1", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
    body: JSON.stringify({ action, ...fields }),
  });
  const data = await response.json();
  if (!response.ok || !data.ok) {
    const error = new Error(data.error?.message || data.error || "Ошибка подключения");
    error.code = data.error?.code || "http_error";
    throw error;
  }
  return data;
}
function status(text) {
  $("status").textContent = text;
}
function append(role, text) {
  const article = document.createElement("article");
  const title = document.createElement("strong");
  title.textContent = role;
  const content = document.createElement("pre");
  content.textContent = text;
  article.append(title, content);
  $("history").append(article);
  $("history").scrollTop = $("history").scrollHeight;
  return content;
}
async function refresh(finalStatus = "") {
  const snap = await api("snapshot");
  const { state, active } = snap;
  connected = true;
  session = state.session_id;
  request = active?.request_id || "";
  cursor = snap.cursor;
  permission = "";
  if ($("permission").open) $("permission").close();
  $("stop").disabled = !request;
  $("ack").hidden = !sessionStorage.getItem(uncertainKey);
  if (active || !finalStatus) {
    $("thought").hidden = !active?.reasoning;
    $("thought").querySelector("pre").textContent = active?.reasoning || "";
  }
  $("activity").textContent = active?.answer_truncated ? "Ранний фрагмент потока недоступен; после завершения проверьте историю." : "";
  $("history").replaceChildren();
  for (const item of state.messages || [])
    append(
      item.role === "user" ? "Вы" : "Ai-lokai",
      String(item.content || ""),
    );
  if (active?.answer) {
    const target = append("Ai-lokai", active.answer);
    target.id = "live-answer";
  }
  if (active?.permission) showPermission(active.permission);
  $("sessions").replaceChildren();
  for (const item of state.sessions || []) {
    const button = document.createElement("button");
    button.textContent = item.preview || "Новый чат";
    button.disabled = Boolean(request);
    button.addEventListener("click", async () => {
      if (changing || request) return;
      changing = true;
      try {
        await api("select", { session_id: item.id });
        await refresh();
      } catch (error) {
        status(error.message);
      } finally {
        changing = false;
      }
    });
    $("sessions").append(button);
  }
  status(
    (sessionStorage.getItem(uncertainKey) ? "Неизвестно, была ли принята предыдущая отправка. Проверьте историю и текущий запрос; автоматического повтора нет." : "") || finalStatus ||
      (!active && snap.terminal?.session_id === session ? `Завершение: ${snap.terminal.status} · ${snap.terminal.finish_reason}` : "") ||
      (state.busy
        ? "Выполняется запрос"
        : "Локальный режим · готовность модели проверяется при отправке"),
  );
}
function showPermission(event) {
        permission = event.id;
        $("command").textContent = event.command || "";
        $("why").textContent = event.why || "";
        const analysis = event.analysis || {};
        $("risk").textContent = [
          analysis.klass && `Тип: ${analysis.klass}`,
          ...(analysis.danger || []).map((x) => `Опасность: ${x}`),
          ...(analysis.sensitive || []).map((x) => `Чувствительный путь: ${x}`),
          ...(analysis.external_targets || []).map((x) => `Внешний путь: ${x}`),
        ].filter(Boolean).join("\n");
        $("allow").disabled = !(event.choices || []).includes("y");
        $("deny").disabled = !(event.choices || []).includes("n");
        if (!$("permission").open) $("permission").showModal();
}
async function poll() {
  if (!request || polling) return;
  polling = true;
  const current = request,
    currentSession = session;
  try {
    const result = await api("events", {
      session_id: currentSession,
      request_id: current,
      after: cursor,
    });
    if (request !== current) return;
    cursor = result.cursor;
    for (const event of result.events) {
      if (event.type === "assistant_delta") {
        let target = document.getElementById("live-answer");
        if (!target) {
          target = append("Ai-lokai", "");
          target.id = "live-answer";
        }
        target.textContent += event.text || "";
      } else if (event.type === "reasoning_delta") {
        $("thought").hidden = false;
        $("thought").querySelector("pre").textContent += event.text || "";
      } else if (event.type === "tool_start") {
        $("activity").textContent =
          `Инструмент: ${event.name || "неизвестно"} · выполняется`;
      } else if (event.type === "tool_end") {
        $("activity").textContent =
          `Инструмент: ${event.name || "неизвестно"} · ${event.status || "завершён"}`;
      } else if (event.type === "permission_request") {
        showPermission(event);
      } else if (
        event.type === "permission_closed" &&
        event.id === permission
      ) {
        permission = "";
        if ($("permission").open) $("permission").close();
      } else if (event.type === "turn_done") {
        request = "";
        $("stop").disabled = true;
        await refresh(`Завершение: ${event.status} · ${event.finish_reason}`);
        break;
      }
    }
  } catch (error) {
    connected = false;
    status("Связь потеряна; восстановление состояния без повторной отправки…");
    try { await refresh(); } catch (_) { /* Retry read-only recovery below. */ }
  } finally {
    polling = false;
    if (request && connected) setTimeout(poll, 250);
    else if (!connected) setTimeout(recover, 1000);
  }
}
$("composer").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!connected || changing || request || sessionStorage.getItem(uncertainKey) || !$("prompt").value.trim()) return;
  changing = true;
  try {
    const text = $("prompt").value;
    sessionStorage.setItem(uncertainKey, "1");
    const result = await api("send", { session_id: session, text });
    sessionStorage.removeItem(uncertainKey);
    request = result.request_id;
    cursor = result.event_cursor;
    permission = "";
    $("prompt").value = "";
    $("thought").hidden = true;
    $("thought").querySelector("pre").textContent = "";
    $("activity").textContent = "";
    const previous = document.getElementById("live-answer");
    if (previous) previous.removeAttribute("id");
    append("Вы", text);
    $("stop").disabled = false;
    status("Генерация…");
    poll();
  } catch (error) {
    // A lost response cannot prove that the backend did not start. Never retry send.
    connected = false;
    status("Неизвестно, принята ли отправка. Восстанавливаем состояние без повтора.");
    setTimeout(recover, 250);
  } finally {
    changing = false;
  }
});
$("stop").addEventListener("click", async () => {
  try {
    await api("stop", { request_id: request });
  } catch (error) {
    status(error.message);
  }
});
$("new").addEventListener("click", async () => {
  if (changing || request) return;
  changing = true;
  try {
    await api("create");
    await refresh();
  } catch (error) {
    status(error.message);
  } finally {
    changing = false;
  }
});
async function resolve(choice) {
  try {
    await api("permission", {
      request_id: request,
      permission_id: permission,
      choice,
    });
  } catch (error) {
    status(error.message);
  }
}
$("allow").addEventListener("click", () => resolve("y"));
$("deny").addEventListener("click", () => resolve("n"));
$("permission").addEventListener("cancel", (event) => {
  event.preventDefault();
  resolve("n");
});
$("ack").addEventListener("click", () => {
  if (!connected || request) return;
  sessionStorage.removeItem(uncertainKey);
  $("ack").hidden = true;
  status("Можно отправить новое сообщение.");
});
async function recover() {
  if (connected || changing) { if (!connected) setTimeout(recover, 1000); return; }
  try {
    await refresh();
    if (request) poll();
  } catch (_) {
    status("Связь недоступна; повторяем только чтение состояния…");
    setTimeout(recover, 1000);
  }
}
recover();
