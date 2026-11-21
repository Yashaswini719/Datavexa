"use client";
import { useState } from "react";

interface Props {
  sql: string;
}

/**
 * Expandable SQL panel. SQL is rendered as plain text only — never evaluated.
 */
export function SqlBlock({ sql }: Props) {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-lg border border-gray-200 text-sm">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between px-4 py-2 text-left font-medium text-gray-600 hover:bg-gray-50"
        aria-expanded={open}
      >
        <span>Generated SQL</span>
        <span aria-hidden>{open ? "▲" : "▼"}</span>
      </button>
      {open && (
        <pre className="overflow-x-auto whitespace-pre-wrap break-words bg-gray-900 p-4 font-mono text-xs text-green-300">
          {sql}
        </pre>
      )}
    </div>
  );
}
