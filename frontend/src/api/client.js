const TOKEN_KEY = "cloudhub_token";

function getToken() {
  return localStorage.getItem(TOKEN_KEY) || "";
}

export function setToken(token) {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken() {
  localStorage.removeItem(TOKEN_KEY);
}

export function readToken() {
  return getToken();
}

function withTimeout(fetchPromise, timeoutMs) {
  if (!timeoutMs || timeoutMs <= 0) return fetchPromise;
  return Promise.race([
    fetchPromise,
    new Promise((_, reject) =>
      setTimeout(() => reject(new Error(`请求超时（>${Math.floor(timeoutMs / 1000)}s）`)), timeoutMs)
    ),
  ]);
}

async function parseError(response) {
  const raw = await response.text();
  try {
    const data = JSON.parse(raw);
    if (typeof data.detail === "string") {
      return data.detail;
    }
    return raw || `HTTP ${response.status}`;
  } catch {
    return raw || `HTTP ${response.status}`;
  }
}

export async function apiRequest(path, options = {}) {
  const headers = { ...(options.headers || {}) };

  if (options.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }

  const token = getToken();
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const response = await withTimeout(
    fetch(`/api${path}`, {
      ...options,
      headers,
    }),
    options.timeoutMs || 60000
  );

  if (!response || typeof response.ok !== "boolean") {
    throw new Error("请求失败：服务端未返回有效响应");
  }

  if (!response.ok) {
    throw new Error(await parseError(response));
  }

  if (response.status === 204) {
    return null;
  }

  return response.json();
}

export async function loginWithPassword(username, password) {
  return apiRequest("/auth/login", {
    method: "POST",
    timeoutMs: 30000,
    body: JSON.stringify({ username, password }),
  });
}
