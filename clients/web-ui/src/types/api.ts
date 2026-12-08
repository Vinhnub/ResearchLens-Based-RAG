export type UILocale = "en" | "vi";
export type UserRole = "system_admin" | "lab_lead" | "researcher";
export type KBPermission = "viewer" | "editor" | "owner";
export type KBVisibility = "private" | "shared" | "public_read";
export type SupportedLanguage = "en" | "vi" | "multi";
export type IngestionStatus = "pending" | "parsing" | "embedding" | "ready" | "failed";
export type QueryMode = "extract" | "synthesize" | "compare";
export type SearchStrategy = "hybrid" | "dense" | "sparse";

export interface APIResponse<T> {
  success: boolean;
  message: string;
  data: T | null;
}

export interface UserRead {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  preferred_language: SupportedLanguage;
  storage_quota_mb: number;
  is_active: boolean;
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in_minutes: number;
  user: UserRead;
}

export interface TopicKB {
  id: string;
  slug: string;
  name: string;
  description: string;
  topic_domain: string;
  language_mode: SupportedLanguage;
  visibility: KBVisibility;
  owner_id: string;
  vector_collection: string;
  raw_prefix: string;
  embedding_model: string;
  chunk_size: number;
  chunk_overlap: number;
  created_at: string;
  updated_at: string;
}

export interface DocumentRecord {
  id: string;
  kb_id: string;
  title: string;
  filename: string;
  authors: string[];
  publication_year: number | null;
  doi: string | null;
  language: SupportedLanguage;
  tags: string[];
  raw_object_key: string;
  parsed_object_key: string | null;
  file_hash: string;
  file_size_bytes: number;
  page_count: number;
  chunk_count: number;
  status: IngestionStatus;
  error_message: string | null;
  uploaded_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface TierSyncReport {
  operation: string;
  raw_storage: boolean;
  metadata_db: boolean;
  vector_db: boolean;
  details: string;
}

export interface CitationSpan {
  chunk_id: string;
  doc_id: string;
  doc_title: string;
  kb_id: string;
  page_number: number;
  section_title: string;
  snippet: string;
  parent_context: string;
  score: number;
  publication_year: number | null;
}

export interface RAGQueryRequest {
  query: string;
  kb_ids: string[];
  mode?: QueryMode;
  strategy?: SearchStrategy;
  response_language?: SupportedLanguage;
  top_k?: number;
  year_from?: number;
  year_to?: number;
  authors?: string[];
  include_references?: boolean;
}

export interface RAGQueryResponse {
  query: string;
  detected_query_language: SupportedLanguage;
  response_language: SupportedLanguage;
  mode: QueryMode;
  strategy: SearchStrategy;
  answer: string;
  citations: CitationSpan[];
  latency_ms: number;
}
