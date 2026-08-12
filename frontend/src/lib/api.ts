import { hc } from "hono/client";
import { queryOptions } from "@tanstack/react-query";
import type { ApiRoutes } from "@backend/src/app";

const CSRF_COOKIE = "expk_csrf";

function readCsrfToken(): string | null {
  const match = document.cookie.split("; ").find((row) => row.startsWith(`${CSRF_COOKIE}=`));
  return match ? decodeURIComponent(match.slice(CSRF_COOKIE.length + 1)) : null;
}

const client = hc<ApiRoutes>("/", {
  fetch: (input: RequestInfo | URL, init?: RequestInit) => {
    const headers = new Headers(init?.headers);
    const method = (init?.method ?? "GET").toUpperCase();
    if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
      const csrf = readCsrfToken();
      if (csrf) headers.set("x-csrf-token", csrf);
    }
    return fetch(input, { ...init, headers, credentials: "include" });
  },
});

export const api = client.api;

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** Unwraps the `{ success, message, data }` envelope every endpoint returns and
 *  turns a non-ok response into a thrown ApiError, so callers only handle data. */
export async function unwrap<T>(response: Response): Promise<T> {
  const body = (await response.json()) as {
    success: boolean;
    message?: string;
    code?: string;
    data?: T;
  };
  if (!response.ok || !body.success) {
    throw new ApiError(body.message ?? "เกิดข้อผิดพลาด", response.status, body.code);
  }
  return body.data as T;
}

export interface CurrentUser {
  id: number;
  name: string;
  email: string;
  role: string;
  avatarUrl: string | null;
  twoFactorEnabled: boolean;
  firstName: string | null;
  lastName: string | null;
  phone: string | null;
  country: string | null;
}

export const currentUserQueryOptions = queryOptions({
  queryKey: ["current-user"],
  queryFn: async (): Promise<CurrentUser | null> => {
    const response = await api.auth.me.$get();
    if (response.status === 401) return null;
    const data = await unwrap<{ user: CurrentUser }>(response);
    return data.user;
  },
  // the session is only invalidated by an explicit login/logout, so never refetch
  // it on focus and never retry a 401 into a redirect loop
  staleTime: Infinity,
  retry: false,
});
