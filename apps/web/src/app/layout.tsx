import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "TablePilot AI — Restaurant Floor & Reservations",
  description:
    "Capacity-protected dining room reservations, live floor protection, QR waitlist, and operations intelligence.",
  manifest: "/manifest.json",
};

export const viewport = {
  themeColor: "#0F766E",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">
        <a
          href="#main-content"
          className="sr-only sr-only-focusable fixed left-2 top-2 z-50 rounded bg-brand-700 px-3 py-2 text-sm font-medium text-white"
        >
          Skip to main content
        </a>
        <div id="main-content" className="min-h-screen">
          {children}
        </div>
      </body>
    </html>
  );
}
