import jwt from "jsonwebtoken";
import { SECRET_KEY } from "./env";

export const ACCESS_TOKEN_TTL = "15m";
export const REFRESH_TOKEN_TTL_DAYS = 7;

// Domain separation: an access token and a refresh token are signed with different
// derived secrets, so a refresh token can never be replayed as an access token
// (and vice versa) even though both are JWTs issued by this service.
const ACCESS_SECRET = `${SECRET_KEY}::access`;
const REFRESH_SECRET = `${SECRET_KEY}::refresh`;

export interface AccessPayload {
  sub: number;
  email: string;
  role: string;
}

export interface RefreshPayload {
  sub: number;
  jti: string;
}

export function signAccessToken(payload: AccessPayload): string {
  return jwt.sign(payload, ACCESS_SECRET, { expiresIn: ACCESS_TOKEN_TTL });
}

export function signRefreshToken(payload: RefreshPayload): string {
  return jwt.sign(payload, REFRESH_SECRET, { expiresIn: `${REFRESH_TOKEN_TTL_DAYS}d` });
}

export function verifyAccessToken(token: string): AccessPayload | null {
  try {
    const decoded = jwt.verify(token, ACCESS_SECRET);
    if (typeof decoded === "string") return null;
    return { sub: Number(decoded.sub), email: String(decoded.email), role: String(decoded.role) };
  } catch {
    return null;
  }
}

export function verifyRefreshToken(token: string): RefreshPayload | null {
  try {
    const decoded = jwt.verify(token, REFRESH_SECRET);
    if (typeof decoded === "string") return null;
    return { sub: Number(decoded.sub), jti: String(decoded.jti) };
  } catch {
    return null;
  }
}
