export type AuthUser = {
  id: string;
  email: string;
  display_name: string;
  status: string;
  organization: { id: string; name: string } | null;
  roles: string[];
  created_at: string;
};

export type AuthTokens = {
  access_token: string;
  refresh_token: string;
  token_type: "bearer";
  expires_in: number;
  user: AuthUser;
};

export type Workspace = {
  id: string;
  organization_id: string;
  owner_id: string;
  name: string;
  type: "research" | "literature" | "dataset" | "imaging" | "report";
  status: "active" | "archived";
  visibility: "private" | "organization";
  settings_json: Record<string, unknown>;
  created_at: string;
};

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export async function apiRequest<T>(
  path: string,
  options: RequestInit & { token?: string } = {},
): Promise<T> {
  const headers = new Headers(options.headers);
  headers.set("content-type", "application/json");
  if (options.token) {
    headers.set("authorization", `Bearer ${options.token}`);
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers,
  });
  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    throw new Error(data.detail ?? "Request failed");
  }

  return data as T;
}

export function saveAuth(tokens: AuthTokens) {
  window.localStorage.setItem("access_token", tokens.access_token);
  window.localStorage.setItem("refresh_token", tokens.refresh_token);
}

export function clearAuth() {
  window.localStorage.removeItem("access_token");
  window.localStorage.removeItem("refresh_token");
}

export function getAccessToken() {
  return window.localStorage.getItem("access_token");
}

export function getRefreshToken() {
  return window.localStorage.getItem("refresh_token");
}
