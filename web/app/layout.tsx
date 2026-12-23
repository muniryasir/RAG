import "@fontsource-variable/schibsted-grotesk";
import "@fontsource-variable/literata";
import "./globals.css";
import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = { title: { default: "Rightshelf", template: "%s | Rightshelf" }, description: "An agency's files, searchable by what is in them." };
export const viewport: Viewport = { themeColor: "#f2f6f8" };

export default function Root({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
