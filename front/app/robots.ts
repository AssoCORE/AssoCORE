import type { MetadataRoute } from "next";

/**
 * Nothing to index: the app is the association's members' space, and its few
 * public pages (donation, newsletter sign-up) are reached from the
 * association's own site. Without this file the proxy answered /robots.txt
 * with a redirect to the login page.
 */
export default function robots(): MetadataRoute.Robots {
  return { rules: { userAgent: "*", disallow: "/" } };
}
