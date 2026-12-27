// Every call to the backend goes through here.
// The login token is kept in localStorage so a page reload keeps you logged in.

const TOKEN_KEY = "tg_token";

export const getToken = () => localStorage.getItem(TOKEN_KEY) || "";
export const setToken = (t) => (t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY));

export class AuthError extends Error {}

export async function api(path, { method = "GET", body } = {}) {
  const token = getToken();
  const res = await fetch(path, {
    method,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (res.status === 401 && token) throw new AuthError("Please log in again");
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = Array.isArray(data.detail) ? data.detail[0]?.msg : data.detail;
    throw new Error(data.message || detail || `Request failed (${res.status})`);
  }
  return data;
}

// POST /api/chat answers as a stream of "data: {...}" lines (Server-Sent Events).
// onEvent is called once per event: tool_call, tool_result, provider_switch, error, message, done.
export async function streamChat(message, onEvent) {
  const res = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${getToken()}` },
    body: JSON.stringify({ message }),
  });
  if (res.status === 401) throw new AuthError("Please log in again");
  if (!res.ok) throw new Error(`Chat failed (${res.status})`);

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop(); // keep any half-received event for the next chunk
    for (const part of parts) {
      if (part.startsWith("data: ")) onEvent(JSON.parse(part.slice(6)));
    }
  }
}

export const rupees = (n) => "₹" + Number(n || 0).toLocaleString("en-IN");