import type { Metadata, Viewport } from "next";
import { IBM_Plex_Mono, Instrument_Serif } from "next/font/google";
import type { CSSProperties, ReactNode } from "react";
import "@/styles/app.css";
import "@/styles/views.css";
import "@/styles/site.css";

// The fonts are served by the site itself (next/font fetches them at build time):
// no request to Google from the page, and no stylesheet holding up the first paint.
const serif = Instrument_Serif({ weight: "400", style: ["normal", "italic"], subsets: ["latin", "latin-ext"], display: "swap" });
const mono = IBM_Plex_Mono({ weight: ["400", "500", "600"], subsets: ["latin", "latin-ext"], display: "swap" });

// next/font names the families itself ("__Instrument_Serif_…"), so the stylesheet's
// --serif and --mono (app.css, on :root) are set again here, on <html>, with them.
const fonts = {
  "--serif": `${serif.style.fontFamily}, "Iowan Old Style", Georgia, serif`,
  "--mono": `${mono.style.fontFamily}, ui-monospace, "Cascadia Mono", Consolas, monospace`,
} as CSSProperties;

export const metadata: Metadata = {
  title: "talão",
  description: "Lê faturas e talões a partir de uma foto e guarda o histórico de despesas.",
  icons: { icon: "/favicon.png", apple: "/apple-touch-icon.png" },
  robots: { index: false, follow: false },
};

export const viewport: Viewport = { width: "device-width", initialScale: 1, colorScheme: "light dark" };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="pt" style={fonts}>
      <body data-state="empty" suppressHydrationWarning>{children}</body>
    </html>
  );
}
