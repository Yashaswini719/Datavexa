"use client";

import { useState } from "react";
import { AnswerCard } from "@/components/AnswerCard";
import { ChartRenderer } from "@/components/ChartRenderer";
import { ChatInput } from "@/components/ChatInput";
import { ErrorBanner } from "@/components/ErrorBanner";
import { LoadingIndicator } from "@/components/LoadingIndicator";
import { ResultTable } from "@/components/ResultTable";
import { SqlBlock } from "@/components/SqlBlock";
import { postQuery, ApiError } from "@/lib/api";
import type { QueryState } from "@/lib/types";

export default function Home() {
  const [question, setQuestion] = useState("");
  const [state, setState] = useState<QueryState>({
    status: "idle",
    data: null,
    error: null,
    requestId: null,
  });

  async function handleSubmit() {
    if (!question.trim()) return;
    setState({ status: "loading", data: null, error: null, requestId: null });
    try {
      const data = await postQuery(question.trim());
      setState({
        status: data.status === "clarification" ? "clarification" : "success",
        data,
        error: null,
        requestId: data.request_id,
      });
    } catch (err) {
      const message = err instanceof ApiError ? err.message : "An unexpected error occurred.";
      const requestId = err instanceof ApiError ? (err.requestId ?? null) : null;
      setState({ status: "error", data: null, error: message, requestId });
    }
  }

  const data = state.data;

  return (
    <main className="mx-auto max-w-5xl px-4 py-10">
      <h1 className="mb-2 text-2xl font-bold text-gray-800">Text-to-SQL Analytics</h1>
      <p className="mb-6 text-sm text-gray-500">
        Ask a question about the e-commerce database. Results are visualized automatically.
      </p>

      <ChatInput
        value={question}
        onChange={setQuestion}
        onSubmit={handleSubmit}
        disabled={state.status === "loading"}
      />

      <div className="mt-6 space-y-4">
        {state.status === "loading" && <LoadingIndicator />}

        {state.status === "error" && (
          <ErrorBanner message={state.error!} requestId={state.requestId} />
        )}

        {state.status === "clarification" && data?.status === "clarification" && (
          <AnswerCard answer="" isClarification clarification={data.clarification} />
        )}

        {state.status === "success" && data?.status === "success" && (
          <>
            <AnswerCard answer={data.answer} />

            {data.columns.length > 0 && data.rows.length > 0 && (
              <ChartRenderer columns={data.columns} rows={data.rows} />
            )}

            {data.sql && <SqlBlock sql={data.sql} />}
            <ResultTable
              columns={data.columns}
              rows={data.rows}
              rowCount={data.row_count}
              truncated={data.truncated}
            />
          </>
        )}
      </div>
    </main>
  );
}
