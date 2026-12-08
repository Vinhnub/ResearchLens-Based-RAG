"use client";

import React, { useMemo, useState } from "react";
import { useLanguage } from "../i18n/LanguageContext";
import type {
  CitationSpan,
  QueryMode,
  SearchStrategy,
  SupportedLanguage,
  TopicKB,
  UserRole,
} from "../types/api";
import { LanguageSwitcher } from "./LanguageSwitcher";

interface ResearchWorkspaceShellProps {
  initialKbs?: TopicKB[];
  userRole?: UserRole;
  onSubmitQuery?: (payload: {
    query: string;
    kbIds: string[];
    mode: QueryMode;
    strategy: SearchStrategy;
    responseLanguage: SupportedLanguage;
    yearFrom?: number;
  }) => Promise<{ answer: string; citations: CitationSpan[] }>;
}

export function ResearchWorkspaceShell({
  initialKbs = [],
  userRole = "researcher",
  onSubmitQuery,
}: ResearchWorkspaceShellProps) {
  const { locale, t } = useLanguage();
  const [selectedKbIds, setSelectedKbIds] = useState<string[]>(() =>
    initialKbs.map((kb) => kb.id)
  );
  const [queryText, setQueryText] = useState("");
  const [mode, setMode] = useState<QueryMode>("synthesize");
  const [strategy, setStrategy] = useState<SearchStrategy>("hybrid");
  const [responseLang, setResponseLang] = useState<SupportedLanguage>(locale);
  const [yearFrom, setYearFrom] = useState<string>("");
  const [answer, setAnswer] = useState<string>("");
  const [citations, setCitations] = useState<CitationSpan[]>([]);
  const [activeCitation, setActiveCitation] = useState<CitationSpan | null>(null);
  const [pdfTab, setPdfTab] = useState<"pdf" | "markdown">("pdf");

  const toggleKb = (kbId: string) => {
    setSelectedKbIds((prev) =>
      prev.includes(kbId) ? prev.filter((id) => id !== kbId) : [...prev, kbId]
    );
  };

  const roleLabel = useMemo(() => t.roles[userRole], [t, userRole]);

  const handleRunQuery = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!queryText.trim() || selectedKbIds.length === 0 || !onSubmitQuery) return;
    const result = await onSubmitQuery({
      query: queryText,
      kbIds: selectedKbIds,
      mode,
      strategy,
      responseLanguage: responseLang,
      yearFrom: yearFrom ? Number(yearFrom) : undefined,
    });
    setAnswer(result.answer);
    setCitations(result.citations);
    setActiveCitation(result.citations[0] ?? null);
  };

  return (
    <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column", fontFamily: "system-ui, sans-serif" }}>
      <header
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          padding: "12px 20px",
          borderBottom: "1px solid #e5e7eb",
        }}
      >
        <div>
          <strong style={{ fontSize: "18px" }}>{t.appTitle}</strong>
          <span style={{ marginLeft: "10px", color: "#6b7280", fontSize: "13px" }}>
            {t.appSubtitle}
          </span>
        </div>
        <nav style={{ display: "flex", gap: "16px", fontSize: "13px", alignItems: "center" }}>
          <span>{t.nav.workspace}</span>
          <span>{t.nav.knowledgeBases}</span>
          <span>{t.nav.ingestionQueue}</span>
          {userRole === "system_admin" && <span>{t.nav.adminConsole}</span>}
          <span
            style={{
              padding: "3px 8px",
              borderRadius: "999px",
              backgroundColor: "#f3f4f6",
              fontSize: "12px",
            }}
          >
            {roleLabel}
          </span>
          <LanguageSwitcher />
        </nav>
      </header>

      <main style={{ flex: 1, display: "grid", gridTemplateColumns: "260px 1fr 1fr", gap: "1px", backgroundColor: "#e5e7eb" }}>
        {/* Left Sidebar: Topic Knowledge Bases */}
        <aside style={{ backgroundColor: "#ffffff", padding: "16px" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "12px" }}>
            <h2 style={{ fontSize: "14px", fontWeight: 600, margin: 0 }}>{t.kbPanel.heading}</h2>
            <button type="button" style={{ fontSize: "12px", padding: "4px 8px" }}>
              {t.kbPanel.createButton}
            </button>
          </div>
          {initialKbs.length === 0 ? (
            <p style={{ fontSize: "13px", color: "#6b7280" }}>{t.kbPanel.emptyState}</p>
          ) : (
            <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "grid", gap: "8px" }}>
              {initialKbs.map((kb) => (
                <li
                  key={kb.id}
                  style={{ padding: "8px", border: "1px solid #e5e7eb", borderRadius: "6px" }}
                >
                  <label style={{ display: "flex", gap: "8px", alignItems: "center", cursor: "pointer" }}>
                    <input
                      type="checkbox"
                      checked={selectedKbIds.includes(kb.id)}
                      onChange={() => toggleKb(kb.id)}
                    />
                    <span style={{ fontSize: "13px", fontWeight: 500 }}>{kb.name}</span>
                  </label>
                  <div style={{ fontSize: "11px", color: "#6b7280", marginTop: "4px" }}>
                    {kb.visibility === "shared" ? t.kbPanel.visibilityShared : t.kbPanel.visibilityPrivate} • {t.kbPanel.syncHealthy}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </aside>

        {/* Center Pane: Query Controls & Grounded Citations */}
        <section style={{ backgroundColor: "#ffffff", padding: "16px", display: "flex", flexDirection: "column", gap: "12px" }}>
          <form onSubmit={handleRunQuery} style={{ display: "grid", gap: "10px" }}>
            <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
              {(["extract", "synthesize", "compare"] as QueryMode[]).map((item) => (
                <button
                  key={item}
                  type="button"
                  onClick={() => setMode(item)}
                  style={{
                    padding: "6px 10px",
                    fontSize: "12px",
                    fontWeight: mode === item ? 600 : 400,
                    backgroundColor: mode === item ? "#111827" : "#f3f4f6",
                    color: mode === item ? "#ffffff" : "#111827",
                    border: "none",
                    borderRadius: "6px",
                    cursor: "pointer",
                  }}
                >
                  {t.queryPanel.modes[item]}
                </button>
              ))}
            </div>

            <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", fontSize: "12px" }}>
              <select value={strategy} onChange={(e) => setStrategy(e.target.value as SearchStrategy)}>
                <option value="hybrid">{t.queryPanel.strategies.hybrid}</option>
                <option value="dense">{t.queryPanel.strategies.dense}</option>
                <option value="sparse">{t.queryPanel.strategies.sparse}</option>
              </select>
              <select
                aria-label={t.queryPanel.filters.responseLang}
                value={responseLang}
                onChange={(e) => setResponseLang(e.target.value as SupportedLanguage)}
              >
                <option value="en">English</option>
                <option value="vi">Tiếng Việt</option>
                <option value="multi">Auto (Multi)</option>
              </select>
              <input
                type="number"
                placeholder={t.queryPanel.filters.yearFrom}
                value={yearFrom}
                onChange={(e) => setYearFrom(e.target.value)}
                style={{ width: "90px" }}
              />
            </div>

            <textarea
              rows={3}
              value={queryText}
              onChange={(e) => setQueryText(e.target.value)}
              placeholder={t.queryPanel.placeholder}
              style={{ width: "100%", padding: "8px", fontSize: "13px" }}
            />
            <button type="submit" style={{ padding: "8px 14px", fontWeight: 600, cursor: "pointer" }}>
              {t.queryPanel.submitButton}
            </button>
          </form>

          {answer && (
            <div style={{ padding: "12px", backgroundColor: "#f9fafb", borderRadius: "6px", fontSize: "13px", whiteSpace: "pre-wrap" }}>
              {answer}
            </div>
          )}

          <div>
            <h3 style={{ fontSize: "13px", fontWeight: 600 }}>{t.queryPanel.citationsHeading}</h3>
            {citations.length === 0 ? (
              <p style={{ fontSize: "12px", color: "#6b7280" }}>{t.queryPanel.noCitations}</p>
            ) : (
              <div style={{ display: "grid", gap: "8px" }}>
                {citations.map((cite) => (
                  <button
                    key={cite.chunk_id}
                    type="button"
                    onClick={() => setActiveCitation(cite)}
                    style={{
                      textAlign: "left",
                      padding: "10px",
                      borderRadius: "6px",
                      border: activeCitation?.chunk_id === cite.chunk_id ? "2px solid #111827" : "1px solid #e5e7eb",
                      backgroundColor: "#ffffff",
                      cursor: "pointer",
                    }}
                  >
                    <div style={{ fontSize: "12px", fontWeight: 600 }}>
                      {cite.doc_title} — {t.pdfViewer.pageIndicator} {cite.page_number} ({cite.section_title})
                    </div>
                    <div style={{ fontSize: "12px", color: "#4b5563", marginTop: "4px" }}>
                      {cite.snippet}
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>
        </section>

        {/* Right Pane: Split-Screen PDF / Parsed Markdown Reader */}
        <section style={{ backgroundColor: "#ffffff", padding: "16px", display: "flex", flexDirection: "column", gap: "12px" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h2 style={{ fontSize: "14px", fontWeight: 600, margin: 0 }}>{t.pdfViewer.heading}</h2>
            <div style={{ display: "flex", gap: "6px" }}>
              <button type="button" onClick={() => setPdfTab("pdf")} style={{ fontSize: "12px", fontWeight: pdfTab === "pdf" ? 600 : 400 }}>
                {t.pdfViewer.rawPdfTab}
              </button>
              <button type="button" onClick={() => setPdfTab("markdown")} style={{ fontSize: "12px", fontWeight: pdfTab === "markdown" ? 600 : 400 }}>
                {t.pdfViewer.parsedMarkdownTab}
              </button>
            </div>
          </div>

          {activeCitation ? (
            <div style={{ border: "1px solid #e5e7eb", borderRadius: "6px", padding: "14px", flex: 1 }}>
              <div style={{ fontSize: "12px", color: "#059669", fontWeight: 600, marginBottom: "8px" }}>
                {t.pdfViewer.highlightActive}: {activeCitation.doc_title} ({t.pdfViewer.pageIndicator} {activeCitation.page_number})
              </div>
              <p style={{ fontSize: "13px", lineHeight: 1.6, whiteSpace: "pre-wrap" }}>
                {pdfTab === "markdown"
                  ? activeCitation.parent_context || activeCitation.snippet
                  : activeCitation.snippet}
              </p>
            </div>
          ) : (
            <p style={{ fontSize: "13px", color: "#6b7280" }}>{t.pdfViewer.emptyPrompt}</p>
          )}
        </section>
      </main>
    </div>
  );
}
