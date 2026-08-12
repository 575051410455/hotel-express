/** Hand-written OpenAPI outline for the dev-only /docs page. It documents the shape
 *  of the API for whoever builds against it (notably the Python worker); it is not
 *  generated from the route definitions, so keep it in step when routes change. */
export const openApiDocument = {
  openapi: "3.0.3",
  info: {
    title: "Express ERP Auto-Key API",
    version: "0.1.0",
    description:
      "Backend สำหรับระบบ Auto-Key เอกสาร Express ERP — จัดคิวงาน, จ่ายงานให้ RPA worker, และติดตามผล",
  },
  servers: [{ url: "/" }],
  components: {
    securitySchemes: {
      cookieAuth: { type: "apiKey", in: "cookie", name: "expk_access" },
      workerToken: { type: "http", scheme: "bearer" },
    },
    schemas: {
      Envelope: {
        type: "object",
        properties: {
          success: { type: "boolean" },
          message: { type: "string" },
          data: { type: "object" },
        },
        required: ["success"],
      },
      Task: {
        type: "object",
        properties: {
          id: { type: "string", format: "uuid" },
          documentType: { type: "string", enum: ["RR", "GR", "PS", "OE", "IV", "SR", "RE"] },
          status: {
            type: "string",
            enum: ["PENDING", "BLOCKED", "QUEUED", "PROCESSING", "COMPLETED", "FAILED", "NEEDS_REVIEW", "CANCELLED"],
          },
          documentNo: { type: "string", nullable: true },
          idempotencyKey: { type: "string" },
          payload: { type: "object" },
          resultData: { type: "object", nullable: true },
          errorMessage: { type: "string", nullable: true },
          screenshotUrl: { type: "string", nullable: true },
        },
      },
    },
  },
  paths: {
    "/health": { get: { summary: "Health check", responses: { "200": { description: "OK" } } } },
    "/api/auth/login": {
      post: { summary: "เข้าสู่ระบบ (รองรับ 2FA และ recovery code)", responses: { "200": { description: "OK" } } },
    },
    "/api/auth/refresh": {
      post: { summary: "หมุน refresh token", responses: { "200": { description: "OK" } } },
    },
    "/api/auth/logout": { post: { summary: "ออกจากระบบ", responses: { "200": { description: "OK" } } } },
    "/api/auth/me": {
      get: { summary: "ผู้ใช้ปัจจุบัน", security: [{ cookieAuth: [] }], responses: { "200": { description: "OK" } } },
    },
    "/api/tasks": {
      get: { summary: "รายการงาน", security: [{ cookieAuth: [] }], responses: { "200": { description: "OK" } } },
      post: { summary: "สร้างงานใหม่", security: [{ cookieAuth: [] }], responses: { "201": { description: "Created" } } },
    },
    "/api/tasks/stats": {
      get: { summary: "สรุปสถานะงาน", security: [{ cookieAuth: [] }], responses: { "200": { description: "OK" } } },
    },
    "/api/tasks/{id}": {
      get: { summary: "รายละเอียดงาน + timeline", security: [{ cookieAuth: [] }], responses: { "200": { description: "OK" } } },
    },
    "/api/tasks/{id}/retry": {
      post: { summary: "สั่งรันใหม่ (หลังตรวจสอบเอกสารซ้ำแล้ว)", security: [{ cookieAuth: [] }], responses: { "200": { description: "OK" } } },
    },
    "/api/worker/claim": {
      post: { summary: "worker รับงานถัดไป", security: [{ workerToken: [] }], responses: { "200": { description: "OK" } } },
    },
    "/api/worker/tasks/{id}/heartbeat": {
      post: { summary: "ต่ออายุ lease", security: [{ workerToken: [] }], responses: { "200": { description: "OK" } } },
    },
    "/api/worker/tasks/{id}/complete": {
      post: { summary: "แจ้งงานสำเร็จพร้อมเลขที่เอกสาร", security: [{ workerToken: [] }], responses: { "200": { description: "OK" } } },
    },
    "/api/worker/tasks/{id}/fail": {
      post: { summary: "แจ้งงานล้มเหลว (requiresReview=true ถ้ากดบันทึกไปแล้ว)", security: [{ workerToken: [] }], responses: { "200": { description: "OK" } } },
    },
    "/api/worker/lookup": {
      get: { summary: "ตรวจว่า idempotencyKey นี้ถูกคีย์ไปแล้วหรือยัง", security: [{ workerToken: [] }], responses: { "200": { description: "OK" } } },
    },
  },
} as const;
