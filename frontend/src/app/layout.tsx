import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Line Watch — NYC wait times",
  description:
    "Crowdsourced wait times and ML-powered predictions for NYC bars, clubs, and restaurants."
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="antialiased font-sans">{children}</body>
    </html>
  );
}
