"use client";

import dynamic from "next/dynamic";
import "swagger-ui-react/swagger-ui.css";

// Swagger UI touches `window` at import time, so it only renders in the browser.
const SwaggerUI = dynamic(() => import("swagger-ui-react"), {
  ssr: false,
  loading: () => (
    <p className="p-6 text-sm text-muted-foreground">Chargement…</p>
  ),
});

/**
 * "Try it out" is off: the browser holds no JWT (the BFF keeps it in an httpOnly
 * cookie), so calls made from here could never authenticate.
 */
export function ApiDocsView({ spec }: { spec: object }) {
  return (
    // Swagger UI ships light-only styles: keep it on a light surface in dark mode.
    <div className="overflow-hidden rounded-xl bg-white text-black [color-scheme:light]">
      <SwaggerUI spec={spec} supportedSubmitMethods={[]} docExpansion="list" />
    </div>
  );
}
