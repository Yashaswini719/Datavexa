/**
 * Automatic chart-type detection from SQL result columns and rows.
 *
 * Rules (design requirements):
 *  - Single numerical result  → KPI card
 *  - Date/time + numerical     → Line chart
 *  - Category + numerical     → Bar chart
 *  - Small categorical dist.   → Pie/donut chart (≤ 8 categories)
 *  - Detailed records          → Data table (always available as fallback)
 *
 * ID-like columns, emails, and unrelated numeric fields are excluded from
 * being used as chart metrics (requirement #9).
 */

import type { ApiRow } from "./types";

export type ChartType = "kpi" | "line" | "bar" | "pie" | "table";

export interface ChartSuggestion {
  recommended: ChartType;
  compatible: ChartType[];
}

export interface ChartDatum {
  label: string;
  value: number | null;
  [key: string]: string | number | null;
}

// ── Column classification ─────────────────────────────────────────────────

const ID_PATTERNS = /(^|_)(id|uuid|guid)(_|$)|_id$|^id$/i;
const EMAIL_PATTERN = /email|e-mail|mail/i;

function looksLikeId(colName: string): boolean {
  return ID_PATTERNS.test(colName);
}

function looksLikeEmail(colName: string): boolean {
  return EMAIL_PATTERN.test(colName);
}

function isNumericValue(v: string | number | null): boolean {
  if (v === null) return false;
  if (typeof v === "number") return true;
  const s = String(v).trim();
  if (s === "") return false;
  // Strip common currency/number formatting, then test
  const cleaned = s.replace(/[$€£¥,\s]/g, "");
  return cleaned !== "" && !isNaN(Number(cleaned)) && isFinite(Number(cleaned));
}

function toNumber(v: string | number | null): number | null {
  if (v === null) return null;
  if (typeof v === "number") return v;
  const s = String(v).trim().replace(/[$€£¥,\s]/g, "");
  if (s === "") return null;
  const n = Number(s);
  return isNaN(n) || !isFinite(n) ? null : n;
}

function isDateValue(v: string | number | null): boolean {
  if (v === null || typeof v === "number") return false;
  const s = String(v).trim();
  // ISO date (2026-10-01), datetime (2026-10-01T12:00:00), or common formats
  if (/^\d{4}-\d{2}-\d{2}/.test(s)) return true;
  if (/^\d{1,2}\/\d{1,2}\/\d{4}/.test(s)) return true;
  if (/^\d{4}\/\d{1,2}\/\d{1,2}/.test(s)) return true;
  // Month name formats (January 2026, Oct 2026, etc.)
  if (/^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|December|November|October|September|August|July|June|May|April|March|February|January)\b/i.test(s)) return true;
  const d = new Date(s);
  return !isNaN(d.getTime()) && s.length > 4;
}

type ColType = "date" | "numeric" | "category" | "id" | "email" | "unknown";

function classifyColumn(colName: string, rows: ApiRow[], colIndex: number): ColType {
  if (looksLikeId(colName)) return "id";
  if (looksLikeEmail(colName)) return "email";

  const values = rows.map((r) => r[colIndex]);
  const nonNull = values.filter((v) => v !== null);
  if (nonNull.length === 0) return "unknown";

  const numericCount = nonNull.filter(isNumericValue).length;
  const dateCount = nonNull.filter(isDateValue).length;
  const ratio = (n: number) => n / nonNull.length;

  if (ratio(dateCount) > 0.7) return "date";
  if (ratio(numericCount) > 0.7) return "numeric";
  return "category";
}

// ── Chart detection ──────────────────────────────────────────────────────

export function detectChartType(
  columns: string[],
  rows: ApiRow[],
): ChartSuggestion {
  if (columns.length === 0 || rows.length === 0) {
    return { recommended: "table", compatible: ["table"] };
  }

  const types = columns.map((col, i) => classifyColumn(col, rows, i));

  // Skip id/email columns from metric consideration
  const usableTypes = types.filter((t) => t !== "id" && t !== "email");
  const hasDate = usableTypes.includes("date");
  const hasNumeric = usableTypes.includes("numeric");
  const hasCategory = usableTypes.includes("category");

  // KPI: single row, single usable numeric value
  if (rows.length === 1 && usableTypes.filter((t) => t === "numeric").length === 1) {
    const compatible: ChartType[] = ["kpi", "table"];
    return { recommended: "kpi", compatible };
  }

  // Line chart: date column + numeric column
  if (hasDate && hasNumeric) {
    const compatible: ChartType[] = ["line", "bar", "table"];
    if (hasCategory && rows.length <= 8) compatible.push("pie");
    return { recommended: "line", compatible };
  }

  // Bar chart: category column + numeric column
  if (hasCategory && hasNumeric) {
    const compatible: ChartType[] = ["bar", "table"];
    if (rows.length <= 8) compatible.push("pie");
    return { recommended: "bar", compatible };
  }

  // Fallback: always show the table
  return { recommended: "table", compatible: ["table"] };
}

// ── Data formatting for Recharts ──────────────────────────────────────────

function findAxisColumns(
  columns: string[],
  rows: ApiRow[],
  types: ColType[],
): { labelCol: number; valueCol: number } {
  const usableIndices = types
    .map((t, i) => ({ t, i }))
    .filter(({ t }) => t !== "id" && t !== "email" && t !== "unknown");

  // Prefer date → category as label, numeric as value
  const dateIdx = usableIndices.find(({ t }) => t === "date")?.i ?? -1;
  const catIdx = usableIndices.find(({ t }) => t === "category")?.i ?? -1;
  const numIdx = usableIndices.find(({ t }) => t === "numeric")?.i ?? -1;

  const labelCol = dateIdx >= 0 ? dateIdx : catIdx >= 0 ? catIdx : -1;
  const valueCol = numIdx >= 0 ? numIdx : -1;

  return { labelCol, valueCol };
}

export function formatChartData(
  columns: string[],
  rows: ApiRow[],
): { data: ChartDatum[]; labelKey: string; valueKey: string } {
  const types = columns.map((col, i) => classifyColumn(col, rows, i));
  const { labelCol, valueCol } = findAxisColumns(columns, rows, types);

  if (valueCol < 0) {
    return { data: [], labelKey: "", valueKey: "" };
  }

  const labelKey = labelCol >= 0 ? columns[labelCol] : "row";
  const valueKey = columns[valueCol];

  const data: ChartDatum[] = rows.map((row, i) => ({
    label: labelCol >= 0 ? String(row[labelCol] ?? "") : `Row ${i + 1}`,
    value: toNumber(row[valueCol]),
    [labelKey]: labelCol >= 0 ? String(row[labelCol] ?? "") : `Row ${i + 1}`,
    [valueKey]: toNumber(row[valueCol]),
  }));

  return { data, labelKey, valueKey };
}

// ── Value formatting for tooltips/labels ──────────────────────────────────

export function formatValue(v: number | null): string {
  if (v === null) return "NULL";
  if (Number.isInteger(v)) return v.toLocaleString();
  return v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function isCurrencyColumn(colName: string): boolean {
  return /price|sales|revenue|total|amount|cost|sum/i.test(colName);
}

// ── Multi-series support (date + category/series + numeric) ────────────────

const MONTH_ABBR = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function formatDateLabel(v: string): string {
  // ISO date/timestamp → "Jan", "Feb", etc.
  const d = new Date(v);
  if (!isNaN(d.getTime()) && v.length > 4) {
    return MONTH_ABBR[d.getUTCMonth()];
  }
  // Already a short month name
  if (MONTH_ABBR.includes(v)) return v;
  return v;
}

export interface MultiSeriesResult {
  data: Record<string, string | number | null>[];
  seriesKeys: string[];
  labelKey: string;
}

export function isMultiSeries(columns: string[], rows: ApiRow[]): boolean {
  if (columns.length < 3 || rows.length === 0) return false;
  const types = columns.map((col, i) => classifyColumn(col, rows, i));
  const usable = types.filter((t) => t !== "id" && t !== "email" && t !== "unknown");
  return usable.includes("date") && usable.includes("category") && usable.includes("numeric");
}

/**
 * Pivot date + category + numeric into multi-series chart data.
 * Each unique category value becomes a separate series column.
 * Dates are sorted chronologically and formatted as month abbreviations.
 * Missing values are left as null (gaps), never invented as zero.
 */
export function formatMultiSeriesData(columns: string[], rows: ApiRow[]): MultiSeriesResult {
  const types = columns.map((col, i) => classifyColumn(col, rows, i));
  const dateIdx = types.findIndex((t) => t === "date");
  const catIdx = types.findIndex((t) => t === "category");
  const numIdx = types.findIndex((t) => t === "numeric");

  if (dateIdx < 0 || catIdx < 0 || numIdx < 0) {
    return { data: [], seriesKeys: [], labelKey: "" };
  }

  const labelKey = "month"; // formatted X-axis label
  const seriesKeys = [...new Set(rows.map((r) => String(r[catIdx])))].sort();

  // Group by date, pivot categories into columns
  const dateMap = new Map<string, Record<string, string | number | null>>();

  for (const row of rows) {
    const rawDate = String(row[dateIdx] ?? "");
    const catVal = String(row[catIdx] ?? "");
    const numVal = toNumber(row[numIdx]);

    if (!dateMap.has(rawDate)) {
      // Initialize all series keys to null (gap), never zero
      const group: Record<string, string | number | null> = { [labelKey]: formatDateLabel(rawDate) };
      for (const sk of seriesKeys) group[sk] = null;
      dateMap.set(rawDate, group);
    }
    const group = dateMap.get(rawDate)!;
    group[catVal] = numVal; // null preserved (gap), never zero
  }

  // Sort chronologically by raw date value
  const sortedDates = [...dateMap.keys()].sort();
  const data = sortedDates.map((d) => dateMap.get(d)!);

  return { data, seriesKeys, labelKey };
}
