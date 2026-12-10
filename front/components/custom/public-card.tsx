import type { ReactNode } from "react";

import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

/**
 * Centered single card for the public, signed-out pages. `fullScreen={false}`
 * centers it in the space it is given instead, e.g. inside the app shell.
 */
export function PublicCard({
  title,
  description,
  icon,
  children,
  fullScreen = true,
}: {
  title: ReactNode;
  description?: ReactNode;
  icon?: ReactNode;
  children?: ReactNode;
  fullScreen?: boolean;
}) {
  return (
    <div
      className={
        fullScreen
          ? "flex min-h-screen items-center justify-center p-6"
          : "flex flex-1 items-center justify-center py-12"
      }
    >
      <Card className="w-full max-w-sm">
        <CardHeader className={icon ? "items-center text-center" : undefined}>
          {icon}
          <CardTitle className="flex flex-wrap items-center justify-center gap-2">
            {title}
          </CardTitle>
          {description && <CardDescription>{description}</CardDescription>}
        </CardHeader>
        {children && <CardContent>{children}</CardContent>}
      </Card>
    </div>
  );
}
