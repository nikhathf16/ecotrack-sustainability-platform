import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = { title: "EcoTrack — Understand your footprint", description: "An India-focused sustainability companion for measuring and reducing your environmental impact." };
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) { return <html lang="en"><body>{children}</body></html>; }
