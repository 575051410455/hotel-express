import {
  boolean,
  index,
  integer,
  jsonb,
  pgEnum,
  pgTable,
  text,
  timestamp,
  uniqueIndex,
  uuid,
  varchar,
} from "drizzle-orm/pg-core";

// ---------------------------------------------------------------------------
// Auth / platform tables
// ---------------------------------------------------------------------------

export const users = pgTable("users", {
  id: integer().primaryKey().generatedAlwaysAsIdentity(),
  name: varchar({ length: 255 }).notNull(),
  email: varchar({ length: 255 }).notNull().unique(),
  passwordHash: varchar("password_hash", { length: 255 }).notNull(),
  role: varchar({ length: 32 }).default("user").notNull(),

  failedLoginAttempts: integer("failed_login_attempts").default(0).notNull(),
  lockedUntil: timestamp("locked_until", { withTimezone: true }),

  twoFactorEnabled: boolean("two_factor_enabled").default(false).notNull(),
  twoFactorCode: varchar("two_factor_code", { length: 255 }),
  twoFactorCodeExpiresAt: timestamp("two_factor_code_expires_at", { withTimezone: true }),

  avatarUrl: text("avatar_url"),
  expiresAt: timestamp("expires_at", { withTimezone: true }),
  emailVerified: boolean("email_verified").default(false).notNull(),

  firstName: varchar("first_name", { length: 120 }),
  lastName: varchar("last_name", { length: 120 }),
  phone: varchar({ length: 40 }),
  country: varchar({ length: 80 }),

  deletedAt: timestamp("deleted_at", { withTimezone: true }),
  createdAt: timestamp("created_at", { withTimezone: true }).defaultNow().notNull(),
  updatedAt: timestamp("updated_at", { withTimezone: true }).defaultNow().notNull(),
});

export const refreshTokens = pgTable(
  "refresh_tokens",
  {
    id: integer().primaryKey().generatedAlwaysAsIdentity(),
    userId: integer("user_id")
      .notNull()
      .references(() => users.id, { onDelete: "cascade" }),
    tokenHash: varchar("token_hash", { length: 255 }).notNull(),
    expiresAt: timestamp("expires_at", { withTimezone: true }).notNull(),
    revokedAt: timestamp("revoked_at", { withTimezone: true }),
    // set when this token was rotated out, so reuse of an old token is detectable
    replacedById: integer("replaced_by_id"),
    createdAt: timestamp("created_at", { withTimezone: true }).defaultNow().notNull(),
  },
  (t) => [uniqueIndex("refresh_tokens_hash_idx").on(t.tokenHash), index("refresh_tokens_user_idx").on(t.userId)],
);

export const recoveryCodes = pgTable("recovery_codes", {
  id: integer().primaryKey().generatedAlwaysAsIdentity(),
  userId: integer("user_id")
    .notNull()
    .references(() => users.id, { onDelete: "cascade" }),
  codeHash: varchar("code_hash", { length: 255 }).notNull(),
  usedAt: timestamp("used_at", { withTimezone: true }),
  createdAt: timestamp("created_at", { withTimezone: true }).defaultNow().notNull(),
});

export const passwordResetTokens = pgTable("password_reset_tokens", {
  id: integer().primaryKey().generatedAlwaysAsIdentity(),
  userId: integer("user_id")
    .notNull()
    .references(() => users.id, { onDelete: "cascade" }),
  tokenHash: varchar("token_hash", { length: 255 }).notNull(),
  expiresAt: timestamp("expires_at", { withTimezone: true }).notNull(),
  usedAt: timestamp("used_at", { withTimezone: true }),
  createdAt: timestamp("created_at", { withTimezone: true }).defaultNow().notNull(),
});

export const rateLimitBuckets = pgTable("rate_limit_buckets", {
  key: varchar({ length: 255 }).primaryKey(),
  count: integer().default(0).notNull(),
  resetAt: timestamp("reset_at", { withTimezone: true }).notNull(),
});

export const auditLogs = pgTable(
  "audit_logs",
  {
    id: integer().primaryKey().generatedAlwaysAsIdentity(),
    userId: integer("user_id").references(() => users.id, { onDelete: "set null" }),
    action: varchar({ length: 120 }).notNull(),
    ipAddress: varchar("ip_address", { length: 64 }),
    userAgent: text("user_agent"),
    metadata: jsonb(),
    createdAt: timestamp("created_at", { withTimezone: true }).defaultNow().notNull(),
  },
  (t) => [index("audit_logs_created_idx").on(t.createdAt)],
);

// ---------------------------------------------------------------------------
// Domain: Express ERP Auto-Key (RPA)
// ---------------------------------------------------------------------------

// PRD §3.1 lists RR/GR/PS/OE/IV/RE but §4.3.2 also specifies the customer credit
// note (SR); it is included here so sales returns are representable.
export const documentTypeEnum = pgEnum("document_type", ["RR", "GR", "PS", "OE", "IV", "SR", "RE"]);

// Wider than the PRD's four states: PENDING/QUEUED/BLOCKED are all "not running
// yet" but mean different things to the dispatcher, and NEEDS_REVIEW exists
// because a financial document must never be auto-retried once Save was pressed.
export const taskStatusEnum = pgEnum("task_status", [
  "PENDING",
  "BLOCKED",
  "QUEUED",
  "PROCESSING",
  "COMPLETED",
  "FAILED",
  "NEEDS_REVIEW",
  "CANCELLED",
]);

export const tasks = pgTable(
  "tasks",
  {
    // uuid rather than the identity convention used above: task ids are handed to
    // an external worker process and appear in URLs, so they should not be guessable.
    id: uuid().primaryKey().defaultRandom(),
    documentType: documentTypeEnum("document_type").notNull(),
    payload: jsonb().notNull(),
    status: taskStatusEnum().default("PENDING").notNull(),

    priority: integer().default(0).notNull(),
    attempts: integer().default(0).notNull(),
    maxAttempts: integer("max_attempts").default(1).notNull(),
    // per document type, not a flat 90s: the PS/RE cash+cheque split-save sequence
    // takes far longer than a plain RR
    timeoutSeconds: integer("timeout_seconds").default(90).notNull(),

    errorCode: varchar("error_code", { length: 80 }),
    errorMessage: text("error_message"),
    screenshotUrl: text("screenshot_url"),

    parentTaskId: uuid("parent_task_id"),
    resultData: jsonb("result_data"),
    // the Express-generated document number (RR.../IV...), lifted out of resultData
    // so it can be indexed and searched
    documentNo: varchar("document_no", { length: 64 }),

    // the worker refuses to key a document twice for the same key; unique here so
    // a duplicate submission is rejected at the API edge as well
    idempotencyKey: varchar("idempotency_key", { length: 191 }).notNull(),

    workerId: varchar("worker_id", { length: 120 }),
    leaseExpiresAt: timestamp("lease_expires_at", { withTimezone: true }),
    startedAt: timestamp("started_at", { withTimezone: true }),
    finishedAt: timestamp("finished_at", { withTimezone: true }),

    createdBy: integer("created_by").references(() => users.id, { onDelete: "set null" }),
    createdAt: timestamp("created_at", { withTimezone: true }).defaultNow().notNull(),
    updatedAt: timestamp("updated_at", { withTimezone: true }).defaultNow().notNull(),
  },
  (t) => [
    uniqueIndex("tasks_idempotency_key_idx").on(t.idempotencyKey),
    index("tasks_status_idx").on(t.status),
    index("tasks_parent_idx").on(t.parentTaskId),
    index("tasks_created_idx").on(t.createdAt),
  ],
);

export const taskEvents = pgTable(
  "task_events",
  {
    id: integer().primaryKey().generatedAlwaysAsIdentity(),
    taskId: uuid("task_id")
      .notNull()
      .references(() => tasks.id, { onDelete: "cascade" }),
    // e.g. "created", "claimed", "step", "dialog", "lease_expired", "completed"
    event: varchar({ length: 80 }).notNull(),
    fromStatus: taskStatusEnum("from_status"),
    toStatus: taskStatusEnum("to_status"),
    message: text(),
    metadata: jsonb(),
    createdAt: timestamp("created_at", { withTimezone: true }).defaultNow().notNull(),
  },
  (t) => [index("task_events_task_idx").on(t.taskId, t.createdAt)],
);

export const workers = pgTable("workers", {
  // the worker's self-declared id, stable across restarts (hostname-based)
  id: varchar({ length: 120 }).primaryKey(),
  hostname: varchar({ length: 191 }),
  version: varchar({ length: 40 }),
  currentTaskId: uuid("current_task_id"),
  lastSeenAt: timestamp("last_seen_at", { withTimezone: true }).defaultNow().notNull(),
  createdAt: timestamp("created_at", { withTimezone: true }).defaultNow().notNull(),
});

export type User = typeof users.$inferSelect;
export type Task = typeof tasks.$inferSelect;
export type NewTask = typeof tasks.$inferInsert;
export type TaskEvent = typeof taskEvents.$inferSelect;
export type WorkerRow = typeof workers.$inferSelect;
