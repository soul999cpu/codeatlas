import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowDownRight, ArrowUpRight, BookOpen, Code2, FileCode2, GitCommitHorizontal,
  GitFork, LoaderCircle, Plus, Search, Sparkles, X,
} from "lucide-react";

import { post, request } from "./api";
import type { AppConfig, Explanation, Repository, SearchMode, SearchResult } from "./api";
import "./style.css";

const modes: Array<{ id: SearchMode; label: string; title: string }> = [
  { id: "hybrid", label: "Hybrid", title: "Combine keyword and meaning-based ranks" },
  { id: "keyword", label: "Keyword", title: "Find identifiers and matching words" },
  { id: "semantic", label: "Semantic", title: "Find code by meaning" },
];
const exampleQueries = [
  "Where are repository files scanned?",
  "How are snapshots saved atomically?",
  "scan_repository",
];

function App() {
  const [config, setConfig] = useState<AppConfig>();
  const [repositories, setRepositories] = useState<Repository[]>([]);
  const [slug, setSlug] = useState("");
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<SearchMode>("hybrid");
  const [result, setResult] = useState<SearchResult>();
  const [selected, setSelected] = useState(0);
  const [explanation, setExplanation] = useState<Explanation>();
  const [submittedQuery, setSubmittedQuery] = useState("");
  const [showImport, setShowImport] = useState(false);
  const [importValue, setImportValue] = useState("");
  const [importToken, setImportToken] = useState("");
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  const repository = repositories.find((item) => item.slug === slug);
  const activeHit = result?.results[selected];

  useEffect(() => {
    let disposed = false;
    async function load() {
      try {
        const options = await request<AppConfig>("/config");
        if (disposed) return;
        setConfig(options);
        if (!options.database_configured) return;
        const indexed = await request<Repository[]>("/repositories");
        if (disposed) return;
        setRepositories(indexed);
        setSlug(indexed[0]?.slug ?? "");
      } catch (failure) {
        if (!disposed) setError(String((failure as Error).message));
      }
    }
    void load();
    return () => { disposed = true; };
  }, []);

  function selectRepository(repositorySlug: string) {
    setSlug(repositorySlug);
    setResult(undefined);
    setExplanation(undefined);
    setSelected(0);
    setError("");
  }

  async function runSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const submitter = (event.nativeEvent as SubmitEvent).submitter;
    const kind = submitter?.getAttribute("value") === "explain" ? "explain" : "search";
    const value = query.trim();
    if (!slug || !value || busy) return;
    setBusy(kind === "search" ? "Searching…" : "Finding cited evidence…");
    setNotice("");
    setError("");
    setExplanation(undefined);
    try {
      const body = { repository: slug, query: value, mode, limit: 6 };
      if (kind === "explain") {
        const answer = await post<Explanation>("/explain", body);
        setExplanation(answer);
        setResult(answer.search);
      } else {
        setResult(await post<SearchResult>("/search", body));
      }
      setSubmittedQuery(value);
      setSelected(0);
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function importRepository(event: FormEvent) {
    event.preventDefault();
    if (busy || !importValue.trim()) return;
    setBusy("Indexing repository…");
    setNotice("");
    setError("");
    try {
      const indexed = await post<Repository>("/repositories", { repository: importValue.trim() }, importToken || undefined);
      setRepositories((existing) => [...existing.filter((item) => item.slug !== indexed.slug), indexed]
        .sort((a, b) => a.slug.localeCompare(b.slug)));
      selectRepository(indexed.slug);
      setNotice(`Indexed ${indexed.file_count} files and ${indexed.chunk_count} code chunks.`);
      setImportValue("");
      setImportToken("");
      setShowImport(false);
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy("");
    }
  }

  return (
    <div className="shell">
      <header className="topbar">
        <a className="brand" href="./" aria-label="CodeAtlas workspace">
          <span className="brand-mark"><Code2 size={21} strokeWidth={2.3} /></span>
          Code<span>Atlas</span>
        </a>
        <a className="api-link" href="/docs" target="_blank" rel="noreferrer"><BookOpen size={16} /> API docs <ArrowUpRight size={13} /></a>
      </header>

      <div className="workspace">
        <aside className="sidebar" aria-label="Repositories">
          <div className="sidebar-heading">
            <h2>Repositories</h2>
            {config?.imports_enabled && (
              <button className="icon-button" type="button" aria-label={showImport ? "Close import" : "Import repository"}
                aria-expanded={showImport} onClick={() => setShowImport(!showImport)} disabled={!!busy}>
                {showImport ? <X size={17} /> : <Plus size={17} />}
              </button>
            )}
          </div>

          {showImport && (
            <form className="import-form" onSubmit={importRepository}>
              <label htmlFor="repository-url">Public GitHub repository</label>
              <input id="repository-url" value={importValue} onChange={(event) => setImportValue(event.target.value)}
                placeholder="owner/repository" maxLength={200} required />
              {config?.import_token_required && (
                <><label htmlFor="import-token">Import token</label>
                  <input id="import-token" type="password" autoComplete="off" value={importToken}
                    onChange={(event) => setImportToken(event.target.value)} required /></>
              )}
              <button type="submit" className="button primary import-submit" disabled={!!busy}>Index repository</button>
            </form>
          )}

          <div className="repo-list">
            {repositories.map((item) => (
              <button key={item.slug} className={`repo-button ${item.slug === slug ? "current" : ""}`}
                type="button" onClick={() => selectRepository(item.slug)} aria-pressed={item.slug === slug} disabled={!!busy}>
                <GitFork size={17} />
                <span className="repo-name"><strong>{item.slug.split("/")[1]}</strong><small>{item.slug.split("/")[0]}</small></span>
              </button>
            ))}
            {!repositories.length && <p className="sidebar-empty">{config ? "No repositories indexed." : "Loading repositories…"}</p>}
          </div>

          {repository && (
            <div className="repo-details">
              <span><FileCode2 size={15} /> {repository.file_count} source files</span>
              <span><Code2 size={15} /> {repository.chunk_count} code chunks</span>
              <a href={`https://github.com/${repository.slug}/tree/${repository.commit_sha}`} target="_blank" rel="noreferrer">
                <GitCommitHorizontal size={15} /> <code>{repository.commit_sha.slice(0, 7)}</code><ArrowUpRight size={13} />
              </a>
            </div>
          )}
        </aside>

        <main id="main">
          <section className="search-panel" aria-label="Code search">
            <div className="context"><GitFork size={16} />{slug || "Code search workspace"}</div>
            <h1>Search your codebase.</h1>
            <p>Find a symbol or ask how something works. Open any result at its exact line on GitHub.</p>
            <form onSubmit={runSearch}>
              <label className="visually-hidden" htmlFor="query">Search query</label>
              <div className="search-box">
                <Search size={21} />
                <input type="search" id="query" value={query} onChange={(event) => setQuery(event.target.value)}
                  maxLength={300} placeholder="e.g. Where are repository files scanned?" required />
                <button type="submit" className="button primary" disabled={!slug || !query.trim() || !!busy}>
                  Search <ArrowDownRight size={15} />
                </button>
              </div>
              <div className="search-tools">
                <div className="modes" role="group" aria-label="Search mode">
                  {modes.map((item) => (
                    <button type="button" key={item.id} title={item.title} onClick={() => setMode(item.id)}
                      aria-pressed={mode === item.id} disabled={!!busy}>{item.label}</button>
                  ))}
                </div>
                <button type="submit" value="explain" className="button explain-button" disabled={!slug || !query.trim() || !!busy}>
                  <Sparkles size={16} /> {config?.explanations_enabled ? "Explain with AI" : "Show evidence"}
                </button>
              </div>
            </form>
            {slug === "soul999cpu/codeatlas" && !result && (
              <div className="examples">
                <span>Try</span>
                {exampleQueries.map((example) => <button type="button" key={example} disabled={!!busy}
                  onClick={() => { setQuery(example); document.getElementById("query")?.focus(); }}>{example}</button>)}
              </div>
            )}
          </section>

          <div className="messages">
            {busy && <p role="status"><LoaderCircle className="spinner" size={16} /> {busy}</p>}
            {notice && <p role="status">{notice}</p>}
            {error && <p role="alert" className="error">{error}</p>}
          </div>

          {!result && !busy && <div className="empty">
            <div className="empty-icon"><FileCode2 size={24} /></div>
            <h2>{repository ? "Ready to search" : "Connect a repository"}</h2>
            <p>{repository ? "Results will show code excerpts alongside their file and line numbers."
              : !config ? "Connecting to the CodeAtlas API…"
              : !config.database_configured ? "Set DATABASE_URL and restart CodeAtlas to enable the index."
              : config.imports_enabled ? "Index a public GitHub repository to start searching its source."
              : "This instance has no indexed repositories."}</p>
            {!repository && config?.imports_enabled && !showImport && (
              <button className="button secondary" type="button" onClick={() => setShowImport(true)}><Plus size={15} /> Import repository</button>
            )}
          </div>}

          {explanation && <section className="explanation" aria-label="Cited evidence">
            <h2><Sparkles size={18} /> {explanation.kind === "gemini" ? "AI explanation" : "Source evidence"}</h2>
            {explanation.claims.length ? (
              <ul>{explanation.claims.map((claim, index) => (
                <li key={index}>{claim.text} {claim.sources.map((source, sourceIndex) => (
                  <button className="citation" key={sourceIndex} type="button" onClick={() => setSelected(source - 1)}
                    aria-label={`Show source ${source}`}>{source}</button>
                ))}</li>
              ))}</ul>
            ) : <p>No excerpts support an answer for this search.</p>}
          </section>}

          {result && <section className="results-section" aria-label="Search results">
            <div className="results-heading"><h2>Results</h2><span>{result.results.length} matches for “{submittedQuery}”</span></div>
            {activeHit ? (
              <div className="results-grid">
                <ol className="hits">
                  {result.results.map((hit, index) => (
                    <li key={hit.source_url}>
                      <button type="button" className={`hit ${selected === index ? "active" : ""}`}
                        aria-pressed={selected === index} onClick={() => setSelected(index)}>
                        <span className="hit-file"><FileCode2 size={16} /> {hit.path}</span>
                        <span className="hit-meta">L{hit.start_line}–{hit.end_line} <span>{hit.matched_by.join(" + ")}</span></span>
                      </button>
                    </li>
                  ))}
                </ol>
                <article className="code-view" aria-label="Source excerpt">
                  <header>
                    <div><FileCode2 size={16} /><strong>{activeHit.path}</strong> <span>{activeHit.language}</span></div>
                    <a href={activeHit.source_url} target="_blank" rel="noreferrer">Open on GitHub <ArrowUpRight size={15} /></a>
                  </header>
                  <pre tabIndex={0}><code>{activeHit.content.split("\n").map((line, index) => (
                    <span className="code-line" key={index}><span aria-hidden="true">{activeHit.start_line + index}</span>{line || " "}</span>
                  ))}</code></pre>
                </article>
              </div>
            ) : <p className="no-results">No matches. Try another term or switch to Hybrid search.</p>}
          </section>}
        </main>
      </div>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
