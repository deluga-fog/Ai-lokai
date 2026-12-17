const KEY = "ai-lokai-desktop-demo-v02";

export const defaults = {
  sidebarOpen: true,
  rightOpen: true,
  sidebarWidth: 238,
  rightWidth: 310,
  scale: 100,
  textSize: 14,
  reducedMotion: false,
  wrapCode: false,
  enterSends: true,
  mode: "simple",
  drafts: {},
};

function load() {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || "{}");
    return {
      ...defaults,
      ...Object.fromEntries(
        Object.keys(defaults)
          .filter((k) => k in raw)
          .map((k) => [k, raw[k]]),
      ),
      drafts: raw.drafts && typeof raw.drafts === "object" ? raw.drafts : {},
    };
  } catch {
    return { ...defaults, drafts: {} };
  }
}

export const state = {
  settings: load(),
  page: "chat",
  rightTab: "context",
  chatId: "demo",
  demoLoaded: true,
  search: "",
  attachments: [],
  messages: [],
  wizardStep: 0,
  wizardValues: {},
};

export function saveSettings() {
  try {
    localStorage.setItem(KEY, JSON.stringify(state.settings));
    return true;
  } catch {
    return false;
  }
}

export function clamp(value, min, max, fallback) {
  const number = Number(value);
  return Number.isFinite(number)
    ? Math.max(min, Math.min(max, number))
    : fallback;
}

export function applySettings() {
  const s = state.settings;
  s.scale = clamp(s.scale, 80, 150, 100);
  s.textSize = clamp(s.textSize, 11, 24, 14);
  s.sidebarWidth = clamp(s.sidebarWidth, 190, 330, 238);
  s.rightWidth = clamp(s.rightWidth, 260, 480, 310);
  const root = document.documentElement;
  root.style.setProperty("--ui-scale", s.scale / 100);
  root.style.setProperty("--message-size", `${s.textSize}px`);
  root.style.setProperty("--sidebar-width", `${s.sidebarWidth}px`);
  root.style.setProperty("--right-width", `${s.rightWidth}px`);
  root.classList.toggle("reduced-motion", Boolean(s.reducedMotion));
  root.classList.toggle("wrap-code", Boolean(s.wrapCode));
}
