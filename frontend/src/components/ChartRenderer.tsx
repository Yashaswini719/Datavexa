"use client";

import { useState } from "react";
import {
  BarChart, Bar, LineChart, Line, PieChart, Pie, Cell,
  XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Legend,
} from "recharts";
import type { ApiRow } from "@/lib/types";
import {
  ChartType, detectChartType, formatChartData, formatValue, isCurrencyColumn,
  isMultiSeries, formatMultiSeriesData,
} from "@/lib/chartDetection";

const PIE_COLORS = [
  "#3b82f6", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6",
  "#ec4899", "#14b8a6", "#f97316",
];

const SERIES_COLORS = ["#3b82f6", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6", "#ec4899"];

interface Props {
  columns: string[];
  rows: ApiRow[];
}

export function ChartRenderer({ columns, rows }: Props) {
  const suggestion = detectChartType(columns, rows);
  const [activeType, setActiveType] = useState<ChartType>(suggestion.recommended);

  if (activeType !== suggestion.recommended && !suggestion.compatible.includes(activeType)) {
    setActiveType(suggestion.recommended);
  }

  if (suggestion.recommended === "table" || columns.length === 0 || rows.length === 0) {
    return null;
  }

  const multiSeries = isMultiSeries(columns, rows) && (activeType === "line" || activeType === "bar");
  const currencyFmt = multiSeries
    ? isCurrencyColumn(columns.find((c) => /revenue|total|sales|amount/i.test(c)) || "")
    : isCurrencyColumn(columns.find((c) => /revenue|total|sales|amount/i.test(c)) || "");

  function formatTooltipValue(v: number | string): string {
    const n = typeof v === "number" ? v : Number(String(v).replace(/[$,\s]/g, ""));
    const formatted = formatValue(isNaN(n) ? null : n);
    return currencyFmt ? `$${formatted}` : formatted;
  }

  // ── Chart switcher buttons ────────────────────────────────────────────
  const switcher = (
    <div className="flex gap-1 rounded-lg bg-gray-100 p-1">
      {suggestion.compatible.map((t) => (
        <button
          key={t}
          type="button"
          onClick={() => setActiveType(t)}
          className={`rounded px-3 py-1 text-xs font-medium transition ${
            activeType === t
              ? "bg-white text-blue-600 shadow-sm"
              : "text-gray-500 hover:text-gray-700"
          }`}
        >
          {t === "kpi" ? "KPI" : t.charAt(0).toUpperCase() + t.slice(1)}
        </button>
      ))}
    </div>
  );

  // ── KPI Card ───────────────────────────────────────────────────────────
  if (activeType === "kpi") {
    const { data, valueKey } = formatChartData(columns, rows);
    const val = data[0]?.value;
    const formatted = formatValue(val);
    const display = currencyFmt ? `$${formatted}` : formatted;
    return (
      <div className="space-y-3">
        {switcher}
        <div className="flex items-center justify-center rounded-lg border border-blue-100 bg-blue-50 p-8">
          <div className="text-center">
            <p className="text-sm font-medium text-gray-500">{columns[0]}</p>
            <p className="mt-2 text-4xl font-bold text-gray-800">{display}</p>
          </div>
        </div>
      </div>
    );
  }

  // ── Multi-series (date + category/series + numeric) ────────────────────
  if (multiSeries) {
    const { data, seriesKeys, labelKey } = formatMultiSeriesData(columns, rows);
    if (data.length === 0 || seriesKeys.length === 0) return null;

    const chart = activeType === "bar" ? (
      <BarChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
        <XAxis dataKey={labelKey} tick={{ fontSize: 12 }} />
        <YAxis tickFormatter={(v) => formatValue(v as number)} tick={{ fontSize: 12 }} width={60} />
        <Tooltip formatter={((v: number | string) => formatTooltipValue(v)) as never} cursor={{ fill: "#f3f4f6" }} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        {seriesKeys.map((key, i) => (
          <Bar key={key} dataKey={key} fill={SERIES_COLORS[i % SERIES_COLORS.length]} radius={[4, 4, 0, 0]} />
        ))}
      </BarChart>
    ) : (
      <LineChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
        <XAxis dataKey={labelKey} tick={{ fontSize: 12 }} />
        <YAxis tickFormatter={(v) => formatValue(v as number)} tick={{ fontSize: 12 }} width={60} />
        <Tooltip formatter={((v: number | string) => formatTooltipValue(v)) as never} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        {seriesKeys.map((key, i) => (
          <Line
            key={key}
            type="monotone"
            dataKey={key}
            stroke={SERIES_COLORS[i % SERIES_COLORS.length]}
            strokeWidth={2}
            dot={{ r: 3 }}
            connectNulls={false}
          />
        ))}
      </LineChart>
    );

    return (
      <div className="space-y-3">
        {switcher}
        <div className="rounded-lg border border-gray-200 p-4">
          <ResponsiveContainer width="100%" height={320}>{chart}</ResponsiveContainer>
        </div>
      </div>
    );
  }

  // ── Single-series charts ────────────────────────────────────────────────
  const { data, labelKey, valueKey } = formatChartData(columns, rows);
  if (data.length === 0 || !valueKey) return null;

  const chart = (
    <ResponsiveContainer width="100%" height={300}>
      {activeType === "line" ? (
        <LineChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
          <XAxis dataKey={labelKey} tick={{ fontSize: 12 }} />
          <YAxis tickFormatter={(v) => formatValue(v as number)} tick={{ fontSize: 12 }} width={60} />
          <Tooltip formatter={((v: number | string) => formatTooltipValue(v)) as never} />
          <Line type="monotone" dataKey={valueKey} stroke="#3b82f6" strokeWidth={2} dot={{ r: 4 }} />
        </LineChart>
      ) : activeType === "bar" ? (
        <BarChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
          <XAxis dataKey={labelKey} tick={{ fontSize: 12 }} />
          <YAxis tickFormatter={(v) => formatValue(v as number)} tick={{ fontSize: 12 }} width={60} />
          <Tooltip formatter={((v: number | string) => formatTooltipValue(v)) as never} cursor={{ fill: "#f3f4f6" }} />
          <Bar dataKey={valueKey} fill="#3b82f6" radius={[4, 4, 0, 0]} />
        </BarChart>
      ) : activeType === "pie" ? (
        <PieChart>
          <Pie data={data} dataKey={valueKey} nameKey={labelKey} cx="50%" cy="50%" outerRadius={100} innerRadius={50}>
            {data.map((_, i) => (
              <Cell key={i} fill={PIE_COLORS[i % PIE_COLORS.length]} />
            ))}
          </Pie>
          <Tooltip formatter={((v: number | string) => formatTooltipValue(v)) as never} />
          <Legend wrapperStyle={{ fontSize: 12 }} />
        </PieChart>
      ) : (
        <></>
      )}
    </ResponsiveContainer>
  );

  return (
    <div className="space-y-3">
      {switcher}
      <div className="rounded-lg border border-gray-200 p-4">
        {chart}
      </div>
    </div>
  );
}
