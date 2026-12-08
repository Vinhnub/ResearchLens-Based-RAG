import React from "react";
import { LanguageProvider } from "../i18n/LanguageContext";

export const metadata = {
  title: "ResearchLens-Based-RAG",
  description: "Bilingual (EN/VI) Microservice RAG Workspace for Researchers",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <LanguageProvider>{children}</LanguageProvider>
      </body>
    </html>
  );
}
