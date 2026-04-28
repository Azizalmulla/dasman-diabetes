import "./globals.css";

export const metadata = {
  title: "Diabetes AI Scientist Workstation",
  description: "Research-first AI scientist workstation for diabetes discovery.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
