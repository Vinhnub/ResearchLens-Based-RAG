import type { TranslationDictionary } from "../types";

export const enDictionary: TranslationDictionary = {
  appTitle: "ResearchLens",
  appSubtitle: "Multilingual Academic RAG Workspace",
  languageLabel: "Interface Language",
  nav: {
    workspace: "Research Workspace",
    knowledgeBases: "Topic Knowledge Bases",
    ingestionQueue: "Ingestion Queue",
    adminConsole: "Admin Console",
  },
  roles: {
    system_admin: "System Admin",
    lab_lead: "Lab Lead",
    researcher: "Researcher",
  },
  kbPanel: {
    heading: "Topic Knowledge Bases",
    createButton: "New Topic DB",
    emptyState: "No Topic Knowledge Bases available yet.",
    syncHealthy: "3-Tier Sync OK (Raw / Meta / Vector)",
    reindexButton: "Re-index KB",
    visibilityPrivate: "Private",
    visibilityShared: "Shared",
  },
  queryPanel: {
    placeholder: "Ask a research question or search passages in English or Vietnamese...",
    submitButton: "Run Query",
    modes: {
      extract: "Extract Passages",
      synthesize: "Synthesize Answer",
      compare: "Compare Papers",
    },
    strategies: {
      hybrid: "Hybrid (Dense + Sparse RRF)",
      dense: "Dense Semantic",
      sparse: "Sparse Keyword / BM25",
    },
    filters: {
      yearFrom: "Year from",
      yearTo: "Year to",
      author: "Author filter",
      responseLang: "Answer language",
    },
    citationsHeading: "Grounded Citations",
    jumpToPage: "Jump to PDF page",
    noCitations: "Submit a query across one or more Topic KBs to inspect page-level citations.",
  },
  pdfViewer: {
    heading: "Source PDF & Citation Inspector",
    pageIndicator: "Page",
    rawPdfTab: "Original PDF",
    parsedMarkdownTab: "Parsed Markdown",
    highlightActive: "Citation region highlighted",
    emptyPrompt: "Select any citation card on the left to open the source document at its exact page.",
  },
  errors: {
    unauthorized: "Session expired. Please sign in again.",
    forbidden: "You do not have permission to perform this action.",
    notFound: "The requested Knowledge Base or document was not found.",
    syncFailed: "Three-tier database synchronization failed. Please check worker logs.",
    networkError: "Unable to reach the ResearchLens API Gateway.",
  },
};
