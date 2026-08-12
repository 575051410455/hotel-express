import { Hono } from "hono";
import { cors } from "hono/cors";
import { logger } from "hono/logger";
import { prettyJSON } from "hono/pretty-json";
import { secureHeaders } from "hono/secure-headers";
import { serveStatic } from "hono/bun";
import { swaggerUI } from "@hono/swagger-ui";
import { ALLOWED_ORIGINS, isProduction } from "./lib/env";
import { getUser } from "./middleware/auth";
import type { AuthEnv } from "./middleware/auth";
import { csrfCheck } from "./middleware/csrf";
import { generalLimiter } from "./middleware/rate-limit";
import { authRoute } from "./routes/auth";
import { usersRoute } from "./routes/users";
import { auditLogsRoute } from "./routes/audit-logs";
import { tasksRoute } from "./routes/tasks";
import { workerRoute } from "./routes/worker";
import { workersRoute } from "./routes/workers";
import { openApiDocument } from "./openapi";

const app = new Hono<AuthEnv>();

app.use(
  "*",
  cors({
    origin: (origin) => (origin && ALLOWED_ORIGINS.includes(origin) ? origin : ALLOWED_ORIGINS[0] ?? ""),
    credentials: true,
    allowHeaders: ["Content-Type", "Authorization", "x-csrf-token"],
    allowMethods: ["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
  }),
);

app.use("*", prettyJSON());

app.use(
  "*",
  secureHeaders({
    // CSP only in production: the Vite dev server needs inline styles and a websocket
    // back to itself, which a strict policy would block.
    contentSecurityPolicy: isProduction
      ? {
          defaultSrc: ["'self'"],
          scriptSrc: ["'self'"],
          styleSrc: ["'self'", "'unsafe-inline'"],
          imgSrc: ["'self'", "data:", "blob:"],
          objectSrc: ["'none'"],
          frameAncestors: ["'none'"],
          connectSrc: ["'self'", ...ALLOWED_ORIGINS],
        }
      : undefined,
  }),
);

app.use("*", logger());

app.use("/api/*", generalLimiter);
app.use("/api/*", csrfCheck);
app.use("/api/*", getUser);

app.use(
  "/uploads/*",
  async (c, next) => {
    await next();
    // uploads include failure screenshots of an accounting screen: never sniffed,
    // never shared-cached, and rendered rather than offered as a download
    c.header("X-Content-Type-Options", "nosniff");
    c.header("Cache-Control", "private, max-age=0, no-store");
    c.header("Content-Disposition", "inline");
  },
  serveStatic({ root: "./" }),
);

const apiRoutes = app
  .basePath("/api")
  .route("/auth", authRoute)
  .route("/users", usersRoute)
  .route("/audit-logs", auditLogsRoute)
  .route("/tasks", tasksRoute)
  .route("/workers", workersRoute)
  .route("/worker", workerRoute);

app.get("/health", (c) => c.json({ status: "ok", timestamp: new Date().toISOString() }));

if (!isProduction) {
  app.get("/api/openapi.json", (c) => c.json(openApiDocument));
  app.get("/docs", swaggerUI({ url: "/api/openapi.json" }));
}

app.notFound((c) => {
  if (c.req.path.startsWith("/api")) {
    return c.json({ success: false, message: "ไม่พบเส้นทางนี้", code: "NOT_FOUND" }, 404);
  }
  return c.json({ success: false, message: "Not found" }, 404);
});

app.onError((error, c) => {
  console.error("[error]", error);
  return c.json({ success: false, message: "เกิดข้อผิดพลาดภายในระบบ", code: "INTERNAL_ERROR" }, 500);
});

// SPA fallback last, so it never shadows /api or /uploads
app.use("*", serveStatic({ root: "../frontend/dist" }));
app.use("*", serveStatic({ path: "../frontend/dist/index.html" }));

export type ApiRoutes = typeof apiRoutes;
export default app;
