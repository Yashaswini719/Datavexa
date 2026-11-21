import type { ApiRow } from "@/lib/types";

interface Props {
  columns: string[];
  rows: ApiRow[];
  rowCount: number;
  truncated: boolean;
}

function renderCell(value: string | number | null): string {
  if (value === null) return "NULL";
  return String(value); // Decimal strings preserved exactly; never re-parsed as float
}

/**
 * Renders query results.
 * - null values are shown as "NULL" (distinct from "0" and from empty).
 * - Decimal strings from the backend are displayed verbatim (no float coercion).
 * - An empty row array shows an explicit "No results" message.
 */
export function ResultTable({ columns, rows, rowCount, truncated }: Props) {
  if (columns.length === 0) return null;

  if (rows.length === 0) {
    return (
      <p className="text-sm italic text-gray-400">
        No results returned for this query.
      </p>
    );
  }

  return (
    <div>
      <div className="overflow-x-auto rounded-lg border border-gray-200">
        <table className="min-w-full text-sm">
          <thead className="bg-gray-100 text-xs uppercase text-gray-500">
            <tr>
              {columns.map((col) => (
                <th key={col} className="whitespace-nowrap px-4 py-2 text-left font-semibold">
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {rows.map((row, ri) => (
              <tr key={ri} className="hover:bg-gray-50">
                {row.map((cell, ci) => (
                  <td
                    key={ci}
                    className={`whitespace-nowrap px-4 py-2 font-mono ${cell === null ? "italic text-gray-400" : "text-gray-800"}`}
                  >
                    {renderCell(cell)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-1 text-xs text-gray-400">
        {rowCount} row{rowCount !== 1 ? "s" : ""}
        {truncated ? " (results were truncated — showing a sample)" : ""}
      </p>
    </div>
  );
}
