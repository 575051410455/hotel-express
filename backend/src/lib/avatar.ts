import { mkdir, writeFile } from "node:fs/promises";
import { extname, join } from "node:path";
import { randomToken } from "./tokens";

const UPLOAD_ROOT = process.env.UPLOAD_DIR ?? "./uploads";
const ALLOWED = new Map([
  ["image/png", ".png"],
  ["image/jpeg", ".jpg"],
  ["image/webp", ".webp"],
]);
const MAX_BYTES = 2 * 1024 * 1024;

export interface StoredFile {
  url: string;
  path: string;
}

export async function storeUpload(subdir: string, file: File): Promise<StoredFile> {
  const ext = ALLOWED.get(file.type);
  if (!ext) throw new Error("รองรับเฉพาะไฟล์ PNG, JPEG หรือ WebP");
  if (file.size > MAX_BYTES) throw new Error("ไฟล์ต้องไม่เกิน 2 MB");

  const dir = join(UPLOAD_ROOT, subdir);
  await mkdir(dir, { recursive: true });
  // Filename is generated, never derived from the upload, so a crafted name cannot
  // escape the upload directory or set the served extension.
  const name = `${randomToken(12)}${ext}`;
  const path = join(dir, name);
  // node:fs rather than Bun.write so this module stays typecheckable from the
  // frontend, which pulls in the backend's types through the @backend alias
  await writeFile(path, Buffer.from(await file.arrayBuffer()));
  return { url: `/uploads/${subdir}/${name}`, path };
}

export function isImagePath(path: string): boolean {
  return [".png", ".jpg", ".jpeg", ".webp"].includes(extname(path).toLowerCase());
}
