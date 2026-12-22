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
