export type ApiEnvelope<T> = { data?: T; errors?: unknown[]; meta?: Record<string, unknown> };

async function readError(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail)) return body.detail.map((item: { msg?: string }) => item.msg).filter(Boolean).join(" ");
    if (typeof body.message === "string") return body.message;
  } catch { /* use status fallback */ }
  return response.status === 401 ? "Please sign in to continue." : `Request failed (${response.status}). Please try again.`;
}

export async function getCsrfToken(): Promise<string> {
  const response = await fetch("/api/v1/auth/csrf", { credentials: "include", cache: "no-store" });
  if (!response.ok) throw new Error(await readError(response));
  const body = await response.json();
  const token = body?.data?.csrf_token;
  if (typeof token !== "string" || !token) throw new Error("Could not initialise the security token. Refresh and try again.");
  return token;
}

export async function apiRequest<T>(path: string, options: RequestInit = {}): Promise<T> {
  const method = (options.method || "GET").toUpperCase();
  const headers = new Headers(options.headers);
  if (options.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) headers.set("X-CSRF-Token", await getCsrfToken());
  const response = await fetch(path, { ...options, method, headers, credentials: "include", cache: "no-store" });
  if (!response.ok) throw new Error(await readError(response));
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export const api = {
  me: () => apiRequest<{ data: { id: string; full_name: string; email: string } }>("/api/v1/auth/me"),
  login: (email: string, password: string) => apiRequest<{ data: { id: string; full_name: string; email: string } }>("/api/v1/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }),
  register: (full_name: string, email: string, password: string) => apiRequest<{ data: { id: string; full_name: string; email: string } }>("/api/v1/auth/register", { method: "POST", body: JSON.stringify({ full_name, email, password }) }),
  logout: () => apiRequest<{ data: { logged_out: boolean } }>("/api/v1/auth/logout", { method: "POST" }),
};
