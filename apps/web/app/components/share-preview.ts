import type { Metadata } from "next";

/** What a shared link to a public page shows. */
export function sharePreview(title: string, description: string): Metadata {
  return {
    openGraph: {
      title,
      description,
      siteName: "aadaa",
      type: "website",
      images: [
        { url: "/social-ivory.png", width: 1200, height: 630, alt: "aadaa" },
      ],
    },
    twitter: { card: "summary_large_image" },
  };
}
