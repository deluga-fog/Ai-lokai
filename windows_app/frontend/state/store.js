import {
  initialModuleState,
  initialProjectModules,
} from "../services/modules-demo.js";

const KEY = document.querySelector('meta[name="b1-csrf"]') ? "ai-lokai-desktop-live-v1" : "ai-lokai-desktop-demo-v02";

export const defaults = {
  sidebarOpen: true,
  rightOpen: false,
  sidebarWidth: 238,
  rightWidth: 310,
  composerWidth: "normal",
  editorWrap: true,
  scale: 100,
  textSize: 16,
  reducedMotion: false,
  wrapCode: false,
  enterSends: true,
  footerVisible: true,
  resourceInterval: 1,
  settingsTab: "interface",
  language: "ru",
  pagePanels: {},
  resourceMetrics: {cpu:true, ram:true, gpu:true, vram:true, shared:true, temp:true, compute:true, power:true, app:true, speed:true},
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
      drafts: raw.drafts && typeof raw.drafts === "object" && !Array.isArray(raw.drafts)
        ? Object.fromEntries(Object.entries(raw.drafts)
            .filter(([id, text]) => typeof id === "string" && typeof text === "string" && text.length > 0)
            .slice(-80).map(([id, text]) => [id, text.slice(0, 30000)]))
        : {},
      composerWidth: ["normal", "wide", "full"].includes(raw.composerWidth) ? raw.composerWidth : defaults.composerWidth,
      editorWrap: typeof raw.editorWrap === "boolean" ? raw.editorWrap : defaults.editorWrap,
      resourceMetrics: {...defaults.resourceMetrics, ...(raw.resourceMetrics && typeof raw.resourceMetrics === "object" ? raw.resourceMetrics : {})},
      resourceInterval: [1,2,5,10].includes(Number(raw.resourceInterval)) ? Number(raw.resourceInterval) : 1,
      settingsTab: ["interface","connection","generation","telemetry","workspace"].includes(raw.settingsTab) ? raw.settingsTab : "interface",
      language: ["ru", "en"].includes(raw.language) ? raw.language : defaults.language,
      pagePanels: raw.pagePanels && typeof raw.pagePanels === "object" && !Array.isArray(raw.pagePanels) ? raw.pagePanels : {},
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
  demoStreamRunning: false,
  demoAttempt: 0,
  wizardStep: 0,
  wizardValues: {},
  demoModules: [
    "cloud",
    "local",
    "coding",
    "blender",
    "vision",
    "voice",
    "telegram",
  ],
  modulePreview: false,
  demoModuleStates: initialModuleState(),
  demoProjects: initialProjectModules(),
  demoProject: "project-a",
  demoPermissions: Object.fromEntries(
    Object.keys(initialModuleState()).map((id) => [id, "ask"]),
  ),
  demoProfile: "custom",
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
  s.textSize = clamp(s.textSize, 14, 24, 16);
  s.sidebarWidth = clamp(s.sidebarWidth, 190, 330, 238);
  s.rightWidth = clamp(s.rightWidth, 260, 480, 310);
  s.composerWidth = ["normal", "wide", "full"].includes(s.composerWidth) ? s.composerWidth : "normal";
  s.editorWrap = s.editorWrap !== false;
  const root = document.documentElement;
  root.lang = s.language === "en" ? "en" : "ru";
  const zoom = s.scale / 100;
  const viewportWidth = Math.max(0, (window.innerWidth || root.clientWidth || 0) / zoom);
  const liveLayout = Boolean(document.querySelector('meta[name="b1-csrf"]'));
  const effectiveSidebar = liveLayout ? (s.sidebarOpen ? s.sidebarWidth : 0) : s.sidebarWidth;
  const effectiveRight = liveLayout ? (s.rightOpen ? s.rightWidth : 0) : s.rightWidth;
  const composerMax = s.composerWidth === "wide" ? "1240px" : s.composerWidth === "full" ? "100%" : "1024px";
  root.style.setProperty("--layout-viewport-width", `${viewportWidth}px`);
  root.style.setProperty("--ui-scale", zoom);
  root.style.setProperty("--chat-scroll-end-gap", `${36 / zoom}px`);
  root.style.setProperty("--chat-compact-frame-min-height", `${60 / zoom}px`);
  root.style.setProperty("--chat-compact-frame-max-height", `${112 / zoom}px`);
  root.style.setProperty("--chat-compact-files-min-height", `${44 / zoom}px`);
  root.style.setProperty("--chat-compact-files-max-height", `${90 / zoom}px`);
  root.style.setProperty("--message-size", `${s.textSize}px`);
  root.style.setProperty("--sidebar-width", `${effectiveSidebar}px`);
  root.style.setProperty("--right-width", `${effectiveRight}px`);
  root.style.setProperty("--composer-max-width", composerMax);
  root.dataset.composerWidth = s.composerWidth;
  root.classList.toggle("reduced-motion", Boolean(s.reducedMotion));
  root.classList.toggle("wrap-code", Boolean(s.wrapCode));
}

const MODULE_KEY = "ai-lokai-desktop-demo-modules-v01";
const moduleIds = Object.keys(initialModuleState());
export function saveDemoModules() {
  try {
    localStorage.setItem(
      MODULE_KEY,
      JSON.stringify({
        demoModules: state.demoModules,
        demoModuleStates: state.demoModuleStates,
        demoProjects: state.demoProjects,
        demoProject: state.demoProject,
        demoPermissions: state.demoPermissions,
        demoProfile: state.demoProfile,
        modulePreview: state.modulePreview,
      }),
    );
    return true;
  } catch {
    return false;
  }
}
export function loadDemoModules() {
  try {
    const data = JSON.parse(localStorage.getItem(MODULE_KEY) || "{}");
    if (Array.isArray(data.demoModules))
      state.demoModules = data.demoModules.filter((id) =>
        moduleIds.includes(id),
      );
    for (const id of moduleIds) {
      if (
        ["absent", "disabled", "active"].includes(data.demoModuleStates?.[id])
      )
        state.demoModuleStates[id] = data.demoModuleStates[id];
      if (["ask", "allow", "deny"].includes(data.demoPermissions?.[id]))
        state.demoPermissions[id] = data.demoPermissions[id];
      for (const project of Object.keys(state.demoProjects)) {
        if (typeof data.demoProjects?.[project]?.[id] === "boolean")
          state.demoProjects[project][id] = data.demoProjects[project][id];
      }
    }
    if (data.demoProject in state.demoProjects)
      state.demoProject = data.demoProject;
    if (
      [
        "ordinary",
        "local",
        "coding",
        "artist",
        "full",
        "custom",
      ].includes(data.demoProfile)
    )
      state.demoProfile = data.demoProfile;
    if (typeof data.modulePreview === "boolean")
      state.modulePreview = data.modulePreview;
  } catch {
    /* Invalid storage is ignored. */
  }
}
export function resetDemoModules() {
  state.demoModules = [...moduleIds];
  state.demoModuleStates = initialModuleState();
  state.demoProjects = initialProjectModules();
  state.demoProject = "project-a";
  state.demoPermissions = Object.fromEntries(
    moduleIds.map((id) => [id, "ask"]),
  );
  state.demoProfile = "custom";
  state.modulePreview = false;
  try {
    localStorage.removeItem(MODULE_KEY);
  } catch {
    return false;
  }
  return true;
}
