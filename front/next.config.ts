import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone", // Enable standalone output for Docker deployment
  // Where the backend sends a payer back from Stripe Checkout, or links a member
  // to (back/app/core/dues.py LINK, payment_requests.link): both live on the
  // profile. The query (`?paid=1`) passes through.
  async redirects() {
    return [
      { source: "/membership", destination: "/profile", permanent: false },
      {
        source: "/payments/request/:id",
        destination: "/profile",
        permanent: false,
      },
    ];
  },
};

export default nextConfig;
