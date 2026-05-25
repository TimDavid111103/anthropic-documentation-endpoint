# Roadmap: Anthropic Docs MCP

## Overview

Build a local pipeline that crawls docs.anthropic.com, chunks content by heading, embeds each chunk via OpenAI, and stores everything in a pgvector-backed PostgreSQL container. A fastmcp server exposes a `query_docs` tool so any Claude Code session can ask a natural language question and get the most relevant doc chunks back. The pipeline has hard dependencies: the database schema must exist before ingestion can write, ingestion must complete before queries return results, and the startup/DX layer wraps the whole thing.

## Phases

**Phase Numbering:**

- Integer phases (1, 2, 3): Planned milestone work
- Decimal phases (2.1, 2.2): Urgent insertions (marked with INSERTED)

Decimal phases appear between their surrounding integers in numeric order.

- [x] **Phase 1: Foundation** - pgvector database container running with schema and HNSW index initialized (completed 2026-05-25)
- [ ] **Phase 2: Ingestion Pipeline** - Full crawl-chunk-embed-store pipeline executable from a single CLI command
- [ ] **Phase 3: MCP Query Server** - fastmcp server exposing `query_docs` tool over stdio transport
- [ ] **Phase 4: Developer Experience** - Single startup script, registration instructions, and env documentation

## Phase Details

### Phase 1: Foundation

**Goal**: pgvector is running in Docker with the correct schema and index ready to accept chunk writes
**Mode:** mvp
**Depends on**: Nothing (first phase)
**Requirements**: INFRA-01, INFRA-02, INFRA-03
**Success Criteria** (what must be TRUE):

  1. `docker run pgvector/pgvector:pg17` starts and stays healthy
  2. `doc_chunks` table exists with all required columns including `embedding vector(1536)`
  3. HNSW index on the embedding column using `vector_cosine_ops` is confirmed present
  4. A test row can be inserted and retrieved by cosine similarity query

**Plans:** 1/1 plans complete
Plans:

- [x] 01-01-PLAN.md -- Bootstrap project, Docker container, schema, HNSW index, and verify-db smoke test

### Phase 2: Ingestion Pipeline

**Goal**: Running `uv run ingest-docs` crawls all docs.anthropic.com pages, chunks by heading, embeds via OpenAI, and populates pgvector — and the operation is idempotent
**Mode:** mvp
**Depends on**: Phase 1
**Requirements**: INGEST-01, INGEST-02, INGEST-03, INGEST-04, INGEST-05, INGEST-06, INGEST-07
**Success Criteria** (what must be TRUE):

  1. `uv run ingest-docs` completes without error and populates the `doc_chunks` table with rows covering docs.anthropic.com
  2. Each stored chunk has a non-empty `url`, `heading_path`, `content`, and `embedding` field
  3. Sections longer than the OpenAI embedding token limit are split into sub-chunks (no truncation errors)
  4. Running `uv run ingest-docs` a second time replaces all data cleanly (TRUNCATE + repopulate, no stale rows)
  5. Crawl and embedding progress (page count, batch count, estimated token cost) are printed during execution

**Plans**: TBD

### Phase 3: MCP Query Server

**Goal**: A fastmcp server is running and a `query_docs` call with a natural language string returns ranked doc chunks with source URLs
**Mode:** mvp
**Depends on**: Phase 2
**Requirements**: QUERY-01, QUERY-02, QUERY-03, QUERY-04, QUERY-05
**Success Criteria** (what must be TRUE):

  1. `query_docs("how do I use tool use?")` returns top-k results ranked by cosine similarity
  2. Each result includes chunk text, source URL, full heading path, and similarity score
  3. The `top_k` parameter is accepted and controls how many results are returned
  4. The server communicates over stdio transport (no HTTP port, compatible with Claude Code subprocess model)
  5. All server logs and error output go to stderr; stdout carries only JSON-RPC messages

**Plans**: TBD
**UI hint**: no

### Phase 4: Developer Experience

**Goal**: The entire system launches with `./start.sh`, and a new user has everything needed to register the server with Claude Code without reading source code
**Mode:** mvp
**Depends on**: Phase 3
**Requirements**: DX-01, DX-02, DX-03
**Success Criteria** (what must be TRUE):

  1. `./start.sh` starts the Docker container, waits for database readiness, runs schema migration, and exits with a success message — all in one command
  2. On successful startup, the script prints the exact `claude mcp add` command to register the server, ready to copy-paste
  3. `.env.example` documents every required environment variable with a description and example value

**Plans**: TBD

## Progress

**Execution Order:**
Phases execute in numeric order: 1 → 2 → 3 → 4

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 1. Foundation | 1/1 | Complete   | 2026-05-25 |
| 2. Ingestion Pipeline | 0/? | Not started | - |
| 3. MCP Query Server | 0/? | Not started | - |
| 4. Developer Experience | 0/? | Not started | - |
