/** 맥 편집 화면이 같은 맥 서버를 부르도록 주소를 붙입니다. */

export function apiUrl(path) {
  return String(path || "");
}

export async function apiFetch(path, options = {}) {
  return fetch(apiUrl(path), options);
}
