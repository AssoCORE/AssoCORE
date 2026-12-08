"use client";

import { ErrorState } from "@/components/custom/error-state";

// Public pages, and the protected layout itself when it throws.
export default function RootError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div className="flex min-h-screen items-center justify-center p-6">
      <ErrorState digest={error.digest} reset={reset} />
    </div>
  );
}
