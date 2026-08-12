import "dotenv/config";

export const isProduction = process.env.NODE_ENV === "production";

const DEV_FALLBACK_SECRET = "dev-only-insecure-secret-please-change-me-32+";

function resolveSecret(): string {
  const secret = process.env.SECRET_KEY;
  if (secret && secret.length >= 32) return secret;

  if (isProduction) {
    throw new Error("SECRET_KEY must be set and at least 32 characters in production");
  }
  console.warn("[env] SECRET_KEY missing or shorter than 32 chars — using an insecure dev fallback");
  return DEV_FALLBACK_SECRET;
}

export const SECRET_KEY = resolveSecret();

export const COOKIE_PREFIX = process.env.COOKIE_PREFIX ?? "expk";
export const COOKIE_DOMAIN = process.env.COOKIE_DOMAIN || undefined;
export const COOKIE_SECURE = process.env.COOKIE_SECURE
  ? process.env.COOKIE_SECURE === "true"
  : isProduction;

export const TRUST_PROXY = process.env.TRUST_PROXY === "true";
export const ALLOW_PUBLIC_REGISTRATION = process.env.ALLOW_PUBLIC_REGISTRATION === "true";

export const FRONTEND_ORIGIN = process.env.FRONTEND_ORIGIN ?? "http://localhost:5173";

export const ALLOWED_ORIGINS = (() => {
  const configured = (process.env.ALLOWED_ORIGINS ?? "")
    .split(",")
    .map((o) => o.trim())
    .filter(Boolean);
  const origins = new Set(configured);
  origins.add(FRONTEND_ORIGIN);
  if (!isProduction) {
    origins.add("http://localhost:5173");
    origins.add("http://localhost:3000");
    origins.add("http://127.0.0.1:5173");
  }
  return [...origins];
})();

// Shared secret the Python RPA worker presents on /api/worker/*. Those routes are
// machine-to-machine so they use a bearer token rather than the cookie session.
export const WORKER_TOKEN = process.env.WORKER_TOKEN ?? "";
