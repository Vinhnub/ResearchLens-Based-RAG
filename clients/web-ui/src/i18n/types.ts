export interface TranslationDictionary {
  appTitle: string;
  appSubtitle: string;
  languageLabel: string;
  nav: {
    workspace: string;
    knowledgeBases: string;
    ingestionQueue: string;
    adminConsole: string;
  };
  roles: {
    system_admin: string;
    lab_lead: string;
    researcher: string;
  };
  kbPanel: {
    heading: string;
    createButton: string;
    emptyState: string;
    syncHealthy: string;
    reindexButton: string;
    visibilityPrivate: string;
    visibilityShared: string;
  };
  queryPanel: {
    placeholder: string;
    submitButton: string;
    modes: {
      extract: string;
      synthesize: string;
      compare: string;
    };
    strategies: {
      hybrid: string;
      dense: string;
      sparse: string;
    };
    filters: {
      yearFrom: string;
      yearTo: string;
      author: string;
      responseLang: string;
    };
    citationsHeading: string;
    jumpToPage: string;
    noCitations: string;
  };
  pdfViewer: {
    heading: string;
    pageIndicator: string;
    rawPdfTab: string;
    parsedMarkdownTab: string;
    highlightActive: string;
    emptyPrompt: string;
  };
  errors: {
    unauthorized: string;
    forbidden: string;
    notFound: string;
    syncFailed: string;
    networkError: string;
  };
}
