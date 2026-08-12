import { getCookie } from "hono/cookie";
import type { MiddlewareHandler } from "hono";
import { ACCESS_COOKIE, CSRF_COOKIE, REFRESH_COOKIE } from "../lib/cookies";
import { safeEqual } from "../lib/tokens";

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

/** Double-submit CSRF check.
 *
 *  Only unsafe methods are checked, and only when the request actually carries an
 *  auth cookie: a request authenticating with `Authorization: Bearer` (the RPA
 *  worker, curl, tests) is not cookie-driven and therefore not CSRF-attackable. */
export const csrfCheck: MiddlewareHandler = async (c, next) => {
  if (SAFE_METHODS.has(c.req.method.toUpperCase())) return next();

  const hasAuthCookie = Boolean(getCookie(c, ACCESS_COOKIE) ?? getCookie(c, REFRESH_COOKIE));
  if (!hasAuthCookie) return next();

  const cookieToken = getCookie(c, CSRF_COOKIE);
  const headerToken = c.req.header("x-csrf-token");
  if (!cookieToken || !headerToken || !safeEqual(cookieToken, headerToken)) {
    return c.json({ success: false, message: "CSRF token ไม่ถูกต้อง", code: "CSRF_FAILED" }, 403);
  }
  await next();
};
