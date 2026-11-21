interface Props {
  message: string;
  requestId?: string | null;
}

export function ErrorBanner({ message, requestId }: Props) {
  return (
    <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">
      <p className="font-medium">Something went wrong</p>
      <p className="mt-1">{message}</p>
      {requestId && (
        <p className="mt-2 font-mono text-xs text-red-400">Request ID: {requestId}</p>
      )}
    </div>
  );
}
