import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone", // Enable standalone output for Docker deployment
  experimental: {
    serverActions: {
      // Uploads go through Server Actions, which refuse bodies over 1 MB by
      // default. The largest the backend accepts is a 20 MB chat attachment.
      bodySizeLimit: "21mb",
    },
  },
  turbopack: {
    resolveAlias: {
      // swagger-ui-react's browser build imports swagger-client's ES modules,
      // which import apidom's. Turbopack resolves apidom's re-exported elements
      // straight to their files and skips the module that attaches `refract`
      // (listed in its sideEffects), so an OpenAPI 3.1 spec, FastAPI's, crashes
      // with "OpenApi3_1Element.refract is not a function". The CommonJS build
      // requires apidom whole, registration included.
      "swagger-client/es/*": "swagger-client/lib/*",
    },
  },
  async redirects() {
    return [
      { source: "/membership", destination: "/profile", permanent: false },
      // The calendar and the events list became one page.
      { source: "/calendar", destination: "/event", permanent: false },
      {
        source: "/payments/request/:id",
        destination: "/profile",
        permanent: false,
      },
    ];
  },
};

export default nextConfig;
