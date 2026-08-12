import type { Context } from "hono";
import { deleteCookie, getCookie, setCookie } from "hono/cookie";
import { COOKIE_DOMAIN, COOKIE_PREFIX, COOKIE_SECURE } from "./env";
import { REFRESH_TOKEN_TTL_DAYS } from "./jwt";

export const ACCESS_COOKIE = `${COOKIE_PREFIX}_access`;
export const REFRESH_COOKIE = `${COOKIE_PREFIX}_refresh`;
export const CSRF_COOKIE = `${COOKIE_PREFIX}_csrf`;

export const CSRF_MAX_AGE = 60 * 60 * 24; // 24h, refreshed on every authenticated request

const base = {
  path: "/",
  sameSite: "Lax",
  secure: COOKIE_SECURE,
  domain: COOKIE_DOMAIN,
} as const;

export function setAccessCookie(c: Context, token: string): void {
  setCookie(c, ACCESS_COOKIE, token, { ...base, httpOnly: true, maxAge: 60 * 15 });
}

export function setRefreshCookie(c: Context, token: string): void {
  setCookie(c, REFRESH_COOKIE, token, {
    ...base,
    httpOnly: true,
    maxAge: 60 * 60 * 24 * REFRESH_TOKEN_TTL_DAYS,
  });
}

// httpOnly is deliberately false here: the SPA has to read this value back out of
// document.cookie to echo it in the x-csrf-token header (double-submit).
export function setCsrfCookie(c: Context, token: string): void {
  setCookie(c, CSRF_COOKIE, token, { ...base, httpOnly: false, maxAge: CSRF_MAX_AGE });
}

export function clearAuthCookies(c: Context): void {
  for (const name of [ACCESS_COOKIE, REFRESH_COOKIE, CSRF_COOKIE]) {
    deleteCookie(c, name, { path: "/", domain: COOKIE_DOMAIN });
  }
}

export function readAccessToken(c: Context): string | undefined {
  const cookie = getCookie(c, ACCESS_COOKIE);
  if (cookie) return cookie;
  const header = c.req.header("authorization");
  if (header?.toLowerCase().startsWith("bearer ")) return header.slice(7).trim();
  return undefined;
}

export function readRefreshToken(c: Context): string | undefined {
  return getCookie(c, REFRESH_COOKIE);
}
