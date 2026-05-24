# Requirements: Anthropic Docs MCP

**Defined:** 2026-05-24
**Core Value:** A Claude Code session can ask a natural language question and instantly get the most relevant Anthropic documentation chunks back as context.

## v1 Requirements

### Infrastructure

- [ ] **INFRA-01**: pgvector PostgreSQL container (`pgvector/pgvector:pg17`) runs as the local database runtime via Docker
- [ ] **INFRA-02**: `doc_chunks` table is initialized with an HNSW index using `vector_cosine_ops` (cosine similarity, matches OpenAI embedding space)
- [ ] **INFRA-03**: Table schema includes `url`, `heading_path`, `page_title`, `content`, `section_depth`, `chunk_index`, `start_char`, `end_char`, `embedding vector(1536)`, and `crawled_at` columns

### Ingestion

- [ ] **INGEST-01**: `uv run ingest-docs` crawls all pages under `docs.anthropic.com` using crawl4ai (Playwright-backed) to handle JS-rendered content
- [ ] **INGEST-02**: Crawled URLs are normalized and deduplicated before any processing begins
- [ ] **INGEST-03**: Page content is split at h1/h2/h3 heading boundaries; the full heading path (e.g. `API Reference > Messages > Authentication`) is prepended to each chunk's text before embedding
- [ ] **INGEST-04**: Sections exceeding the OpenAI embedding token limit are further split to stay within bounds (guarded via tiktoken)
- [ ] **INGEST-05**: Chunks are embedded in batches via the OpenAI `text-embedding-3-small` API and written to pgvector
- [ ] **INGEST-06**: Crawl progress (page count) and embedding progress (batch count, estimated token cost) are printed during execution
- [ ] **INGEST-07**: Re-crawl is a full-table TRUNCATE + repopulate — idempotent, no stale chunk drift

### Query (MCP Server)

- [ ] **QUERY-01**: fastmcp MCP server exposes a `query_docs` tool that accepts a natural language query string and an optional `top_k` integer (default 5)
- [ ] **QUERY-02**: `query_docs` embeds the query via OpenAI and returns the top-k most similar chunks ranked by cosine distance
- [ ] **QUERY-03**: Each result includes chunk text, source URL, full heading path, and similarity score
- [ ] **QUERY-04**: MCP server uses stdio transport (compatible with Claude Code's subprocess model)
- [ ] **QUERY-05**: All server logging and errors route to stderr; stdout is reserved exclusively for the JSON-RPC stream

### Developer Experience

- [ ] **DX-01**: `./start.sh` starts the Docker container, polls `pg_isready` until the database is healthy, and runs schema migration before the server is ready
- [ ] **DX-02**: Startup script prints the `claude mcp add` registration command upon successful startup so the user can copy-paste it
- [ ] **DX-03**: `.env.example` documents all required environment variables (`OPENAI_API_KEY`, `DATABASE_URL`, and any configurable defaults)

## v2 Requirements

### Advanced Search

- **SRCH-01**: Hybrid BM25 + vector search (pg_bm25 extension) to improve recall on exact-identifier queries
- **SRCH-02**: Cross-encoder re-ranking pass after initial vector retrieval to improve result precision
- **SRCH-03**: Metadata filtering in `query_docs` (e.g. filter by doc section or heading depth)

### Ingestion Optimization

- **INGEST-V2-01**: Incremental re-crawl using `content_hash` comparison — only re-embed pages whose content changed
- **INGEST-V2-02**: Scheduled automatic re-crawl (cron-based, configurable interval)

### Developer Experience

- **DX-V2-01**: `top_k` and chunk content truncation limit configurable via `.env` without code changes

## Out of Scope

| Feature | Reason |
|---------|--------|
| Auth / API key protection for MCP server | Local-only personal tool — no network exposure, no security surface |
| Multi-user support | Single developer tool by design |
| Remote hosting or deployment | Runs entirely on localhost; hosting adds complexity with no benefit |
| HTTP / SSE MCP transport | stdio is correct for Claude Code; SSE deprecated as of early 2026 |
| LLM answer synthesis inside `query_docs` | Tool returns doc chunks, not generated answers — keeps it composable |
| Web UI for search | Claude Code is the interface; a separate UI adds no value |
| Non-Anthropic documentation sources | Scoped to `docs.anthropic.com` only for v1 |
| Scheduled auto-refresh | Manual re-crawl on demand; docs don't change frequently enough to justify automation in v1 |

## Traceability

Updated during roadmap creation.

| Requirement | Phase | Status |
|-------------|-------|--------|
| INFRA-01 | Phase 1 | Pending |
| INFRA-02 | Phase 1 | Pending |
| INFRA-03 | Phase 1 | Pending |
| INGEST-01 | Phase 2 | Pending |
| INGEST-02 | Phase 2 | Pending |
| INGEST-03 | Phase 2 | Pending |
| INGEST-04 | Phase 2 | Pending |
| INGEST-05 | Phase 2 | Pending |
| INGEST-06 | Phase 2 | Pending |
| INGEST-07 | Phase 2 | Pending |
| QUERY-01 | Phase 3 | Pending |
| QUERY-02 | Phase 3 | Pending |
| QUERY-03 | Phase 3 | Pending |
| QUERY-04 | Phase 3 | Pending |
| QUERY-05 | Phase 3 | Pending |
| DX-01 | Phase 4 | Pending |
| DX-02 | Phase 4 | Pending |
| DX-03 | Phase 4 | Pending |

**Coverage:**
- v1 requirements: 18 total
- Mapped to phases: 18
- Unmapped: 0

---
*Requirements defined: 2026-05-24*
*Last updated: 2026-05-24 after roadmap creation — all 18 requirements mapped*
