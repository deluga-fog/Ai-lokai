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
  scale: 100,
  textSize: 16,
  reducedMotion: false,
  wrapCode: false,
  enterSends: true,
  footerVisible: true,
  resourceInterval: 1,
  settingsTab: "interface",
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
      drafts: raw.drafts && typeof raw.drafts === "object" ? raw.drafts : {},
      resourceMetrics: {...defaults.resourceMetrics, ...(raw.resourceMetrics && typeof raw.resourceMetrics === "object" ? raw.resourceMetrics : {})},
      resourceInterval: [1,2,5,10].includes(Number(raw.resourceInterval)) ? Number(raw.resourceInterval) : 1,
      settingsTab: ["interface","connection","generation","telemetry","workspace"].includes(raw.settingsTab) ? raw.settingsTab : "interface",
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
  demoTask: { status: "Не запущена", progress: 0 },
  wizardStep: 0,
  wizardValues: {},
  demoModules: [
    "cloud",
    "local",
    "coding",
    "blender",
    "images",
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
  const root = document.documentElement;
  root.style.setProperty("--ui-scale", s.scale / 100);
  root.style.setProperty("--message-size", `${s.textSize}px`);
  root.style.setProperty("--sidebar-width", `${s.sidebarWidth}px`);
  root.style.setProperty("--right-width", `${s.rightWidth}px`);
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
        "images",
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
