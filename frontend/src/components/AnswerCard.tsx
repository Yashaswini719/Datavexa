import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

interface Props {
  answer: string;
  isClarification?: boolean;
  clarification?: string | null;
}

/**
 * Renders the AI answer as Markdown (bold, tables, lists, etc.)
 * without allowing raw HTML injection. Clarification questions are
 * rendered the same way.
 */
export function AnswerCard({ answer, isClarification, clarification }: Props) {
  const content = isClarification && clarification ? clarification : answer;

  if (isClarification) {
    const display = (content || "").trim() ||
      "I couldn't interpret that question. Could you rephrase it, or specify a table, metric, and time period?";
    return (
      <div className="rounded-lg border border-yellow-200 bg-yellow-50 p-4 text-sm text-yellow-800">
        <p className="mb-2 font-medium">Clarification needed</p>
        <MarkdownRender content={display} />
      </div>
    );
  }

  return (
    <div className="rounded-lg border border-blue-100 bg-blue-50 p-4 text-base text-gray-800">
      <MarkdownRender content={content} />
    </div>
  );
}

/** Shared Markdown renderer — disallows raw HTML, supports GFM tables. */
function MarkdownRender({ content }: { content: string }) {
  return (
    <div className="prose prose-sm max-w-none prose-table:overflow-x-auto prose-th:border prose-th:border-gray-200 prose-th:bg-gray-50 prose-th:px-3 prose-th:py-1.5 prose-th:text-left prose-td:border prose-td:border-gray-200 prose-td:px-3 prose-td:py-1.5 [&_table]:w-full [&_table]:border-collapse">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          // Ensure tables scroll on small screens
          table: ({ children }) => (
            <div className="overflow-x-auto">
              <table className="min-w-full text-sm">{children}</table>
            </div>
          ),
          // Strong/bold: render inline without breaking layout
          strong: ({ children }) => (
            <strong className="font-semibold text-gray-900">{children}</strong>
          ),
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
