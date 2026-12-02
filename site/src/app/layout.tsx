import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import "@/styles/app.css";
import "@/styles/views.css";
import "@/styles/site.css";

export const metadata: Metadata = {
  title: "talão",
  description: "Lê faturas e talões a partir de uma foto e guarda o histórico de despesas.",
  icons: { icon: "/favicon.png", apple: "/apple-touch-icon.png" },
  robots: { index: false, follow: false },
};

export const viewport: Viewport = { width: "device-width", initialScale: 1, colorScheme: "light dark" };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="pt">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="" />
        {/* eslint-disable-next-line @next/next/no-page-custom-font */}
        <link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=Instrument+Serif:ital@0;1&display=swap" rel="stylesheet" />
      </head>
      <body data-state="empty" suppressHydrationWarning>{children}</body>
    </html>
  );
}
