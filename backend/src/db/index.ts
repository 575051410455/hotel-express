import { drizzle } from "drizzle-orm/node-postgres";
import pg from "pg";
import "dotenv/config";
import * as schema from "./schema";

const connectionString = process.env.DATABASE_URL;
if (!connectionString) throw new Error("DATABASE_URL is not set");

// "no-verify" is for managed providers that hand out a self-signed cert; it is a
// deliberate downgrade, not a default — hence the explicit env value.
function sslConfig(): pg.PoolConfig["ssl"] {
  switch (process.env.DATABASE_SSL) {
    case "require":
      return { rejectUnauthorized: true };
    case "no-verify":
      return { rejectUnauthorized: false };
    default:
      return false;
  }
}

export const pool = new pg.Pool({
  connectionString,
  ssl: sslConfig(),
  max: Number(process.env.DATABASE_POOL_MAX ?? 10),
});

export const db = drizzle(pool, { schema });
export { schema };
