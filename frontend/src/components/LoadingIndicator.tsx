export function LoadingIndicator() {
  return (
    <div role="status" aria-label="Loading" className="flex items-center gap-2 text-gray-500 text-sm">
      <span className="inline-block h-4 w-4 animate-spin rounded-full border-2 border-gray-400 border-t-transparent" />
      Thinking…
    </div>
  );
}
