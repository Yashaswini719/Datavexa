/**
 * Tests for automatic chart-type detection logic.
 */
import { describe, it, expect } from "vitest";
import {
  detectChartType, formatChartData, formatValue, isCurrencyColumn,
} from "@/lib/chartDetection";
import type { ApiRow } from "@/lib/types";

describe("detectChartType", () => {
  it("recommends KPI for a single numerical result", () => {
    const result = detectChartType(["total_sales"], [["31965.91"]]);
    expect(result.recommended).toBe("kpi");
    expect(result.compatible).toContain("table");
  });

  it("recommends line chart for date + numerical", () => {
    const cols = ["month", "total_sales"];
    const rows: ApiRow[] = [
      ["2026-01-01", "1000.00"],
      ["2026-02-01", "2000.00"],
      ["2026-03-01", "1500.00"],
    ];
    const result = detectChartType(cols, rows);
    expect(result.recommended).toBe("line");
    expect(result.compatible).toContain("bar");
  });

  it("recommends bar chart for category + numerical", () => {
    const cols = ["category", "count"];
    const rows: ApiRow[] = [
      ["Electronics", "150"],
      ["Books", "80"],
      ["Clothing", "120"],
    ];
    const result = detectChartType(cols, rows);
    expect(result.recommended).toBe("bar");
    expect(result.compatible).toContain("table");
  });

  it("recommends pie for small categorical distribution (<=8 rows)", () => {
    const cols = ["status", "count"];
    const rows: ApiRow[] = [
      ["paid", "40"],
      ["shipped", "30"],
      ["completed", "20"],
    ];
    const result = detectChartType(cols, rows);
    // bar is recommended, but pie should be compatible (<=8 rows)
    expect(result.compatible).toContain("pie");
  });

  it("does NOT recommend pie for >8 categories", () => {
    const cols = ["category", "count"];
    const rows: ApiRow[] = Array.from({ length: 10 }, (_, i) => [`cat${i}`, String(i * 10)]);
    const result = detectChartType(cols, rows);
    expect(result.compatible).not.toContain("pie");
  });

  it("falls back to table when no usable numeric columns", () => {
    const cols = ["customer_id", "first_name", "email"];
    const rows: ApiRow[] = [["1", "Alice", "a@x.com"]];
    const result = detectChartType(cols, rows);
    expect(result.recommended).toBe("table");
  });

  it("excludes ID-like columns from metrics", () => {
    const cols = ["customer_id", "order_count"];
    const rows: ApiRow[] = [["1", "5"], ["2", "3"], ["3", "7"]];
    const result = detectChartType(cols, rows);
    // customer_id is excluded (id-like), so bar chart on order_count
    expect(result.recommended).not.toBe("kpi");
  });

  it("excludes email columns from metrics", () => {
    const cols = ["email", "order_count"];
    const rows: ApiRow[] = [["a@x.com", "5"], ["b@x.com", "3"]];
    const result = detectChartType(cols, rows);
    // email is excluded; order_count is numeric → bar (category=email excluded, but order_count is numeric only)
    // Actually with 1 numeric and no category/date → table fallback (no category axis)
    expect(result.recommended).toBe("table");
  });

  it("returns table for empty results", () => {
    const result = detectChartType([], []);
    expect(result.recommended).toBe("table");
  });

  it("handles null values in data without crashing", () => {
    const cols = ["category", "total"];
    const rows: ApiRow[] = [["A", null], ["B", "100"]];
    const result = detectChartType(cols, rows);
    expect(result.recommended).toBe("bar");
  });
});

describe("formatChartData", () => {
  it("formats category + value rows into chart data", () => {
    const { data, labelKey, valueKey } = formatChartData(
      ["category", "count"],
      [["Electronics", "150"], ["Books", "80"]],
    );
    expect(data).toHaveLength(2);
    expect(data[0].label).toBe("Electronics");
    expect(data[0].value).toBe(150);
    expect(labelKey).toBe("category");
    expect(valueKey).toBe("count");
  });

  it("strips currency formatting from numeric strings", () => {
    const { data } = formatChartData(["currency", "total"], [["USD", "$3,165.91"]]);
    expect(data[0].value).toBe(3165.91);
  });

  it("preserves null values in chart data", () => {
    const { data } = formatChartData(["category", "total"], [["A", null], ["B", "100"]]);
    expect(data[0].value).toBeNull();
  });
});

describe("formatValue", () => {
  it("formats integers with locale separators", () => {
    expect(formatValue(1500)).toBe("1,500");
  });

  it("formats decimals with 2 places", () => {
    expect(formatValue(31965.91)).toBe("31,965.91");
  });

  it("renders NULL for null", () => {
    expect(formatValue(null)).toBe("NULL");
  });
});

describe("isCurrencyColumn", () => {
  it("detects sales/total/price columns", () => {
    expect(isCurrencyColumn("total_sales")).toBe(true);
    expect(isCurrencyColumn("price")).toBe(true);
    expect(isCurrencyColumn("revenue")).toBe(true);
  });

  it("does not flag count/name columns", () => {
    expect(isCurrencyColumn("order_count")).toBe(false);
    expect(isCurrencyColumn("first_name")).toBe(false);
  });
});


// ── Multi-series regression: MONTH + CURRENCY + REVENUE ──────────────────
import { isMultiSeries, formatMultiSeriesData, formatDateLabel } from "@/lib/chartDetection";

describe("Multi-series detection (MONTH/CURRENCY/REVENUE)", () => {
  const cols = ["month", "currency", "revenue"];
  const rows: ApiRow[] = [
    ["2026-01-01T00:00:00+00:00", "USD", "1000.00"],
    ["2026-01-01T00:00:00+00:00", "EUR", "500.00"],
    ["2026-02-01T00:00:00+00:00", "USD", "1200.00"],
    ["2026-02-01T00:00:00+00:00", "EUR", "600.00"],
    ["2026-03-01T00:00:00+00:00", "USD", "1500.00"],
    ["2026-03-01T00:00:00+00:00", "EUR", "700.00"],
  ];

  it("detects multi-series when date + category + numeric present", () => {
    expect(isMultiSeries(cols, rows)).toBe(true);
  });

  it("pivots into separate series per currency, sorted chronologically", () => {
    const { data, seriesKeys, labelKey } = formatMultiSeriesData(cols, rows);
    expect(labelKey).toBe("month");
    expect(seriesKeys).toEqual(["EUR", "USD"]);
    expect(data).toHaveLength(3); // 3 unique months
    // Jan data
    expect(data[0]["month"]).toBe("Jan");
    expect(data[0]["USD"]).toBe(1000);
    expect(data[0]["EUR"]).toBe(500);
    // Feb data
    expect(data[1]["month"]).toBe("Feb");
    expect(data[1]["USD"]).toBe(1200);
    // Mar data
    expect(data[2]["month"]).toBe("Mar");
    expect(data[2]["EUR"]).toBe(700);
  });

  it("preserves null gaps — does not invent zero revenue", () => {
    const rowsWithGap: ApiRow[] = [
      ["2026-01-01T00:00:00+00:00", "USD", "1000.00"],
      ["2026-02-01T00:00:00+00:00", "USD", "1200.00"],
      // EUR has no Feb data → should be null, not 0
      ["2026-01-01T00:00:00+00:00", "EUR", "500.00"],
    ];
    const { data, seriesKeys } = formatMultiSeriesData(cols, rowsWithGap);
    expect(data).toHaveLength(2); // Jan, Feb
    expect(data[0]["EUR"]).toBe(500);
    expect(data[1]["EUR"]).toBeNull(); // gap, not zero
    expect(data[1]["USD"]).toBe(1200);
  });

  it("detects ISO timestamps as date columns", () => {
    // The exact ISO format from PostgreSQL timestamptz
    const isoRows: ApiRow[] = [
      ["2026-01-01T00:00:00+00:00", "USD", "100"],
      ["2026-02-01T00:00:00+00:00", "USD", "200"],
    ];
    expect(isMultiSeries(["month", "currency", "revenue"], isoRows)).toBe(true);
    // Also without timezone suffix
    const plainRows: ApiRow[] = [
      ["2026-01-01", "USD", "100"],
      ["2026-02-01", "USD", "200"],
    ];
    expect(isMultiSeries(["month", "currency", "revenue"], plainRows)).toBe(true);
  });

  it("does NOT sum across currencies", () => {
    const { data } = formatMultiSeriesData(cols, rows);
    // Each currency is a separate series — there's no combined total
    expect(data[0]).not.toHaveProperty("total");
    expect(Object.keys(data[0]).sort()).toEqual(["EUR", "USD", "month"]);
  });
});

describe("formatDateLabel", () => {
  it("formats ISO dates as month abbreviations", () => {
    expect(formatDateLabel("2026-01-01T00:00:00+00:00")).toBe("Jan");
    expect(formatDateLabel("2026-10-01")).toBe("Oct");
    expect(formatDateLabel("2026-12-15")).toBe("Dec");
  });

  it("passes through already-short labels", () => {
    expect(formatDateLabel("Jan")).toBe("Jan");
  });
});
