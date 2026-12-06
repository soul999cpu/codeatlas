export type SearchMode = "hybrid" | "keyword" | "semantic";

export interface Repository {
  slug: string;
  commit_sha: string;
  file_count: number;
  chunk_count: number;
  indexed_at: string;
}

export interface AppConfig {
  database_configured: boolean;
  imports_enabled: boolean;
  import_token_required: boolean;
  explanations_enabled: boolean;
}

export interface SearchHit {
  path: string;
  language: string;
  start_line: number;
  end_line: number;
  content: string;
  source_url: string;
  matched_by: Array<"keyword" | "semantic">;
}

export interface SearchResult {
  repository: string;
  commit_sha: string;
  mode: SearchMode;
  results: SearchHit[];
}

export interface Explanation {
  kind: "gemini" | "evidence";
  claims: Array<{ text: string; sources: number[] }>;
  search: SearchResult;
}

export async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, options);
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(typeof error?.detail === "string" ? error.detail : `Request failed (${response.status}).`);
  }
  return response.json() as Promise<T>;
}

export function post<T>(path: string, body: object, token?: string) {
  const headers = new Headers({ "Content-Type": "application/json" });
  if (token) headers.set("Authorization", `Bearer ${token}`);
  return request<T>(path, { method: "POST", headers, body: JSON.stringify(body) });
}
