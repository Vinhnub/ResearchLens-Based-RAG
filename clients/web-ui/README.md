# ResearchLens Web UI Foundation (EN / VI Bilingual)

This directory contains the Next.js / TypeScript frontend foundation for **ResearchLens-Based-RAG**:

- **Typed API Client (`src/types/api.ts`, `src/lib/apiClient.ts`)**: Mirrors backend Pydantic schemas 1-to-1, automatically attaches `Accept-Language` (`en` / `vi`), and syncs user language preferences (`PATCH /api/v1/auth/preferences`).
- **Bilingual i18n Layer (`src/i18n/`)**: Type-safe `TranslationDictionary` with complete **English** (`dictionaries/en.ts`) and **Vietnamese** (`dictionaries/vi.ts`) translations, browser locale detection, and `localStorage` persistence via `LanguageProvider`.
- **Split-Screen Workspace Shell (`src/components/ResearchWorkspaceShell.tsx`, `src/components/LanguageSwitcher.tsx`)**: Instant `EN | Tiếng Việt` switcher, multi-KB selection sidebar, query/citation pane, and right-hand PDF/Markdown citation inspector.

In **Phase 4** ([ROADMAP.md](../../docs/ROADMAP.md)), this shell will be connected to live `react-pdf` page rendering with bounding-box (`bbox`) highlights, batch PDF drag-and-drop uploads, Chunk Editor, and the Admin Console.
