/**
 * Task 9.6 — API client unit tests.
 * Uses global fetch mocking (no real network).
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { postQuery, ApiError } from "@/lib/api";

function mockFetch(status: number, body: unknown) {
  global.fetch = vi.fn().mockResolvedValueOnce({
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as Response);
}

beforeEach(() => {
  vi.restoreAllMocks();
});

const SUCCESS_RESPONSE = {
  status: "success",
  question: "What were the total sales in October 2026?",
  sql: "SELECT ...",
  columns: ["currency", "total_sales"],
  rows: [["USD", "31965.91"]],
  row_count: 1,
  truncated: false,
  answer: "Total sales in October 2026 were USD 31965.91.",
  request_id: "abc123",
};

describe("postQuery", () => {
  it("returns a success response and preserves Decimal strings", async () => {
    mockFetch(200, SUCCESS_RESPONSE);
    const res = await postQuery("What were the total sales in October 2026?");
    expect(res.status).toBe("success");
    if (res.status === "success") {
      expect(res.rows[0][1]).toBe("31965.91"); // exact string, not float
      expect(res.columns).toEqual(["currency", "total_sales"]);
    }
  });

  it("returns a clarification response", async () => {
    mockFetch(200, {
      status: "clarification",
      question: "show me the thing",
      sql: null,
      columns: [],
      rows: [],
      row_count: 0,
      truncated: false,
      answer: null,
      clarification: "Could you clarify?",
      request_id: "clar1",
    });
    const res = await postQuery("show me the thing");
    expect(res.status).toBe("clarification");
    if (res.status === "clarification") {
      expect(res.clarification).toBe("Could you clarify?");
      expect(res.sql).toBeNull();
    }
  });

  it("throws ApiError on 400 with the error envelope code", async () => {
    mockFetch(400, { error: { code: "invalid_question", message: "Required.", request_id: "r1" } });
    await expect(postQuery("")).rejects.toMatchObject({
      name: "ApiError",
      code: "invalid_question",
      requestId: "r1",
    });
  });

  it("throws ApiError on 422 (sql_validation_failed)", async () => {
    mockFetch(422, { error: { code: "sql_validation_failed", message: "Not allowed.", request_id: "r2" } });
    await expect(postQuery("drop tables")).rejects.toMatchObject({ code: "sql_validation_failed" });
  });

  it("throws ApiError on 502 (llm_error)", async () => {
    mockFetch(502, { error: { code: "llm_error", message: "AI unavailable.", request_id: "r3" } });
    await expect(postQuery("anything")).rejects.toMatchObject({ code: "llm_error" });
  });

  it("throws ApiError on 503 (database_unavailable)", async () => {
    mockFetch(503, { error: { code: "database_unavailable", message: "DB down.", request_id: "r4" } });
    await expect(postQuery("anything")).rejects.toMatchObject({ code: "database_unavailable" });
  });

  it("throws ApiError on 429 (rate_limited)", async () => {
    mockFetch(429, { error: { code: "rate_limited", message: "Slow down.", request_id: "r5" } });
    await expect(postQuery("anything")).rejects.toMatchObject({ code: "rate_limited" });
  });

  it("handles rows with NULL values as JavaScript null", async () => {
    mockFetch(200, {
      ...SUCCESS_RESPONSE,
      columns: ["total"],
      rows: [[null]],
      row_count: 1,
      answer: "No sales.",
    });
    const res = await postQuery("q");
    if (res.status === "success") {
      expect(res.rows[0][0]).toBeNull();
    }
  });

  it("handles genuine zero string values without coercion", async () => {
    mockFetch(200, { ...SUCCESS_RESPONSE, columns: ["currency", "total"], rows: [["USD", "0.00"]] });
    const res = await postQuery("q");
    if (res.status === "success") {
      expect(res.rows[0][1]).toBe("0.00"); // zero as exact string
    }
  });

  it("handles empty row array for no-results responses", async () => {
    mockFetch(200, { ...SUCCESS_RESPONSE, columns: ["c"], rows: [], row_count: 0, answer: "Nothing." });
    const res = await postQuery("q");
    if (res.status === "success") {
      expect(res.rows).toHaveLength(0);
      expect(res.row_count).toBe(0);
    }
  });
});


// Clarification fallback: empty clarification text should not show blank
// This is tested indirectly via AnswerCard; API layer just needs to pass through
it("handles clarification with empty note gracefully", async () => {
  mockFetch(200, {
    status: "clarification",
    question: "q",
    sql: null, columns: [], rows: [], row_count: 0, truncated: false,
    answer: null,
    clarification: "",   // empty → fallback message should display
    request_id: "cx1",
  });
  const res = await postQuery("q");
  expect(res.status).toBe("clarification");
  if (res.status === "clarification") {
    // The API still returns the empty string; the component handles display
    expect(res.clarification).toBe("");
  }
});
