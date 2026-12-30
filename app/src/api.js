/** 브라우저와 아이폰 앱이 같은 화면 코드를 쓰도록 서버 주소를 붙입니다. */

const STORAGE_KEY = "smartpic_api_base";

export function isNativeApp() {
  return Boolean(window.Capacitor && window.Capacitor.isNativePlatform && window.Capacitor.isNativePlatform());
}

export function defaultApiBase() {
  if (isNativeApp()) return "http://127.0.0.1:8765";
  return "";
}

export function getApiBase() {
  const saved = (localStorage.getItem(STORAGE_KEY) || "").trim().replace(/\/$/, "");
  if (saved) return saved;
  return defaultApiBase();
}

export function setApiBase(value) {
  const next = String(value || "").trim().replace(/\/$/, "");
  if (next) localStorage.setItem(STORAGE_KEY, next);
  else localStorage.removeItem(STORAGE_KEY);
  return getApiBase();
}

export function apiUrl(path) {
  const suffix = String(path || "");
  if (/^https?:\/\//.test(suffix)) return suffix;
  const base = getApiBase();
  if (!base) return suffix;
  return suffix.startsWith("/") ? `${base}${suffix}` : `${base}/${suffix}`;
}
