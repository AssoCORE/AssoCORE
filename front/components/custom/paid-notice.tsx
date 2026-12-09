import { CircleCheck } from "lucide-react";

/** Shown where Stripe Checkout sends a payer back (`?paid=1`): the webhook decides. */
export function PaidNotice({ children }: { children: React.ReactNode }) {
  return (
    <output className="flex items-start gap-2 rounded-md border border-primary/40 bg-primary/5 px-3 py-2 text-sm">
      <CircleCheck className="mt-0.5 size-4 shrink-0 text-primary" />
      <span>{children}</span>
    </output>
  );
}
