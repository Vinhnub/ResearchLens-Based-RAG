import type {
  APIResponse,
  DocumentRecord,
  RAGQueryRequest,
  RAGQueryResponse,
  TierSyncReport,
  TokenResponse,
  TopicKB,
} from "../types/api";

export class ResearchLensClient {
  private token: string | null = null;

  constructor(private readonly baseUrl: string = "http://localhost:8000") {}

  setAccessToken(token: string): void {
    this.token = token;
  }

  private headers(extra?: Record<string, string>): Record<string, string> {
    const headers: Record<string, string> = { ...extra };
    if (this.token) {
      headers.Authorization = `Bearer ${this.token}`;
    }
    return headers;
  }

  private async request<T>(path: string, init?: RequestInit): Promise<T> {
    const res = await fetch(`${this.baseUrl}${path}`, {
      ...init,
      headers: this.headers(init?.headers as Record<string, string> | undefined),
    });
    if (!res.ok) {
      const body = await res.text();
      throw new Error(`ResearchLens API error (${res.status}): ${body}`);
    }
    return (await res.json()) as T;
  }

  async login(email: string, password: string): Promise<TokenResponse> {
    const resp = await this.request<TokenResponse>("/api/v1/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    this.token = resp.access_token;
    return resp;
  }

  async listKBs(): Promise<TopicKB[]> {
    const resp = await this.request<APIResponse<TopicKB[]>>("/api/v1/kbs");
    return resp.data ?? [];
  }

  async createKB(payload: {
    slug: string;
    name: string;
    topic_domain?: string;
    language_mode?: "en" | "vi" | "multi";
    visibility?: "private" | "shared" | "public_read";
  }): Promise<TopicKB> {
    const resp = await this.request<APIResponse<TopicKB>>("/api/v1/kbs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!resp.data) throw new Error("Missing Topic KB payload");
    return resp.data;
  }

  async uploadDocument(
    kbId: string,
    file: File,
    meta: { title: string; publicationYear?: number; authors?: string[] }
  ): Promise<DocumentRecord> {
    const form = new FormData();
    form.append("file", file);
    form.append("title", meta.title);
    form.append("authors_json", JSON.stringify(meta.authors ?? []));
    if (meta.publicationYear) {
      form.append("publication_year", String(meta.publicationYear));
    }
    const resp = await this.request<APIResponse<DocumentRecord>>(`/api/v1/kbs/${kbId}/documents`, {
      method: "POST",
      body: form,
    });
    if (!resp.data) throw new Error("Missing Document payload");
    return resp.data;
  }

  async deleteDocument(kbId: string, docId: string): Promise<TierSyncReport> {
    const resp = await this.request<APIResponse<TierSyncReport>>(
      `/api/v1/kbs/${kbId}/documents/${docId}`,
      { method: "DELETE" }
    );
    if (!resp.data) throw new Error("Missing TierSyncReport payload");
    return resp.data;
  }

  async query(payload: RAGQueryRequest): Promise<RAGQueryResponse> {
    const resp = await this.request<APIResponse<RAGQueryResponse>>("/api/v1/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!resp.data) throw new Error("Missing RAGQueryResponse payload");
    return resp.data;
  }
}
