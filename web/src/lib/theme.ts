export type ThemeMode = "dark" | "light";

export const THEME_STORAGE_KEY = "querymate-theme";
export const SIDEBAR_STORAGE_KEY = "querymate-sidebar-collapsed";
export const DEFAULT_THEME: ThemeMode = "dark";

export function isThemeMode(value: unknown): value is ThemeMode {
  return value === "dark" || value === "light";
}

/**
 * Static inline script injected into <head> to apply persisted theme before
 * first paint and prevent flash of the wrong color scheme.
 */
export const THEME_INIT_SCRIPT = `(function(){try{var k='${THEME_STORAGE_KEY}';var t=window.localStorage.getItem(k);document.documentElement.setAttribute('data-theme',t==='light'||t==='dark'?t:'${DEFAULT_THEME}');}catch(e){document.documentElement.setAttribute('data-theme','${DEFAULT_THEME}');}})();`;
