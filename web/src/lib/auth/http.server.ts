import "server-only";

import { NextResponse } from "next/server";

export const LOGIN_MAX_BODY_BYTES = 4096;
export const LOGOUT_MAX_BODY_BYTES = 1024;

export type BodyReadResult =
  | { readonly ok: true; readonly data: unknown }
  | {
      readonly ok: false;
      readonly status: 400 | 413;
      readonly code: "INVALID_REQUEST" | "PAYLOAD_TOO_LARGE";
      readonly message: string;
    };

export function noStoreJson(
  body: unknown,
  init: { status?: number; headers?: Record<string, string> } = {},
): NextResponse {
  const headers = new Headers(init.headers);
  headers.set(
    "Cache-Control",
    "no-store, no-cache, must-revalidate, private",
  );
  headers.set("Pragma", "no-cache");
  headers.set("X-Content-Type-Options", "nosniff");
  return NextResponse.json(body, {
    status: init.status ?? 200,
    headers,
  });
}

export function authErrorResponse(
  status: number,
  code: string,
  message: string,
  extraHeaders?: Record<string, string>,
): NextResponse {
  return noStoreJson(
    { error: { code, message } },
    { status, headers: extraHeaders },
  );
}

/**
 * Safely parse a JSON body while enforcing strict declared and streamed byte caps.
 */
export async function readJsonBodyWithLimit(
  request: Request,
  maxBytes: number,
): Promise<BodyReadResult> {
  const rawCl = request.headers.get("content-length");
  if (rawCl !== null) {
    const trimmed = rawCl.trim();
    if (!/^\d+$/.test(trimmed)) {
      return {
        ok: false,
        status: 400,
        code: "INVALID_REQUEST",
        message: "Invalid request.",
      };
    }
    if (Number(trimmed) > maxBytes) {
      return {
        ok: false,
        status: 413,
        code: "PAYLOAD_TOO_LARGE",
        message: "Request body is too large.",
      };
    }
  }

  let totalBytes = 0;
  const chunks: Uint8Array[] = [];

  if (request.body) {
    const reader = request.body.getReader();
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) {
          break;
        }
        totalBytes += value.byteLength;
        if (totalBytes > maxBytes) {
          await reader.cancel();
          return {
            ok: false,
            status: 413,
            code: "PAYLOAD_TOO_LARGE",
            message: "Request body is too large.",
          };
        }
        chunks.push(value);
      }
    } catch {
      return {
        ok: false,
        status: 400,
        code: "INVALID_REQUEST",
        message: "Invalid request body.",
      };
    }
  }

  const combined = new Uint8Array(totalBytes);
  let offset = 0;
  for (const chunk of chunks) {
    combined.set(chunk, offset);
    offset += chunk.byteLength;
  }

  const text = new TextDecoder("utf-8", { fatal: false }).decode(combined);
  if (!text.trim()) {
    return {
      ok: false,
      status: 400,
      code: "INVALID_REQUEST",
      message: "Request body must be valid JSON.",
    };
  }

  try {
    return { ok: true, data: JSON.parse(text) };
  } catch {
    return {
      ok: false,
      status: 400,
      code: "INVALID_REQUEST",
      message: "Request body must be valid JSON.",
    };
  }
}
