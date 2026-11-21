/** Exact mirror of the backend API response contracts (design.md §3). */

export type ApiRow = (string | number | null)[];

export interface SuccessResponse {
  status: "success";
  question: string;
  sql: string;
  columns: string[];
  /** Rows contain exact Decimal strings from the backend (never floats). */
  rows: ApiRow[];
  row_count: number;
  truncated: boolean;
  answer: string;
  request_id: string;
}

export interface ClarificationResponse {
  status: "clarification";
  question: string;
  sql: null;
  columns: [];
  rows: [];
  row_count: 0;
  truncated: false;
  answer: null;
  clarification: string;
  request_id: string;
}

export interface ApiErrorDetail {
  code: string;
  message: string;
  request_id: string;
}

export interface ApiErrorResponse {
  error: ApiErrorDetail;
}

export type QueryResponse = SuccessResponse | ClarificationResponse;

export interface QueryState {
  status: "idle" | "loading" | "success" | "clarification" | "error";
  data: QueryResponse | null;
  error: string | null;
  requestId: string | null;
}
