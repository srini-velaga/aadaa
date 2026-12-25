import type { MetadataRoute } from "next";
import { palette } from "./palette";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "aadaa",
    short_name: "aadaa",
    // Installed copies are known by their first address, so opening elsewhere keeps it.
    id: "/",
    start_url: "/overview",
    display: "standalone",
    background_color: palette.ivory,
    theme_color: palette.ivory,
    icons: [192, 512].flatMap((size) => {
      const attributes = { sizes: `${size}x${size}`, type: "image/png" };
      return [
        { ...attributes, src: `/app-${size}.png` },
        {
          ...attributes,
          src: `/maskable-${size}.png`,
          purpose: "maskable" as const,
        },
      ];
    }),
  };
}
