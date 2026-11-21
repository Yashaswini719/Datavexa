/**
 * Typed browser-side API client.
 * Uses NEXT_PUBLIC_API_URL (always a browser-reachable URL; never server-side).
 * SQL returned by the backend is treated as data/text; never evaluated.
 */
import type { ApiErrorResponse, QueryResponse } from "./types";

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "";

export class ApiError extends Error {
  constructor(
    public readonly code: string,
    message: string,
    public readonly requestId?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export async function postQuery(question: string): Promise<QueryResponse> {
  const res = await fetch(`${BASE}/api/v1/query`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });

  if (!res.ok) {
    let code = "api_error";
    let message = `HTTP ${res.status}`;
    let reqId: string | undefined;
    try {
      const body: ApiErrorResponse = await res.json();
      code = body.error.code;
      message = body.error.message;
      reqId = body.error.request_id;
    } catch {
      // keep defaults
    }
    throw new ApiError(code, message, reqId);
  }

  return res.json() as Promise<QueryResponse>;
}
