import type { MetadataRoute } from "next";

import { PRODUCT_IDENTITY } from "@/lib/productIdentity";

/**
 * Web application manifest (PWA name, short name, icons).
 *
 * The product identity is owned by the deployment — the product owner sets it in
 * `web/lib/productIdentity.ts`. Tenant administrators cannot change it.
 */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: PRODUCT_IDENTITY.applicationTitle,
    short_name: PRODUCT_IDENTITY.displayName,
    description: PRODUCT_IDENTITY.description,
    start_url: "/",
    display: "standalone",
    background_color: "#ffffff",
    theme_color: "#111827",
    icons: [
      {
        src: PRODUCT_IDENTITY.faviconSrc,
        sizes: "any",
        type: "image/svg+xml",
        purpose: "any",
      },
    ],
  };
}
