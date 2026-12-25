import type { Metadata } from "next";
import localFont from "next/font/local";
import "./globals.css";

// One UI typeface. The Source Serif 4 files and licence stay in ./fonts but are not loaded.
// The variable goes on <html>: --font-sans is worked out there, and <body> is too late.
const controls = localFont({ src: "./fonts/InterTight.ttf", weight: "100 900", variable: "--font-controls", display: "swap" });

export const metadata: Metadata = {
  title: "ReFrame",
  description: "Bring the feel of a reference edit to your own footage.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en" className={controls.variable}><body>{children}</body></html>;
}
