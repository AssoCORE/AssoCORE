"use client";

import { ErrorState } from "@/components/custom/error-state";

// Inside the app shell, so the sidebar stays usable when one page fails.
export default function ProtectedError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div className="flex flex-1 items-center justify-center py-12">
      <ErrorState digest={error.digest} reset={reset} />
    </div>
  );
}
