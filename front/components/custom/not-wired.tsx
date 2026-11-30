import { FlaskConical } from "lucide-react";

import { cn } from "@/lib/utils";

/**
 * Marks UI that runs on mock data because its backend isn't merged yet.
 * Wiring the feature means replacing the `lib/mock/*` import, then deleting this badge.
 */
export function NotWired({
  issue,
  className,
}: {
  /** The backend issue that will provide the data, e.g. 178. */
  issue: number;
  className?: string;
}) {
  return (
    <span
      title={`Données fictives : le backend arrive avec l'issue #${issue}. Rien n'est enregistré.`}
      className={cn(
        "inline-flex items-center gap-1 rounded-full border border-dashed border-amber-500/60 bg-amber-500/10 px-2 py-0.5 text-[11px] font-medium text-amber-700 dark:text-amber-300",
        className
      )}
    >
      <FlaskConical className="size-3" />
      Aperçu · backend #{issue}
    </span>
  );
}
