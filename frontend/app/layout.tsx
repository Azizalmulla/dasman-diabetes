import "./globals.css";
import type { ReactNode } from "react";

export const metadata = {
  title: "Diabetes AI Scientist Workstation",
  description: "Research-first AI scientist workstation for diabetes discovery.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
