---
phase: 01-foundation
plan: "01"
subsystem: infrastructure
tags: [pgvector, docker, python, uv, psycopg, hnsw, walking-skeleton]
dependency_graph:
  requires: []
  provides:
    - pgvector Docker container (anthropic-docs-pg) on localhost:5433
    - doc_chunks table with full INFRA-03 schema and HNSW index
    - setup-db CLI entry point (idempotent schema migration)
    - verify-db CLI entry point (end-to-end smoke test)
    - uv project with all v1 dependencies pinned in uv.lock
  affects:
    - Phase 2 (ingestion): can now write chunks to doc_chunks table
    - Phase 3 (MCP server): can now query doc_chunks by cosine similarity
    - Phase 4 (startup script): setup-db entry point ready for start.sh
tech_stack:
  added:
    - pgvector/pgvector:pg17 (Docker)
    - psycopg[binary]>=3.2.10
    - pgvector>=0.4.2
    - numpy>=1.24.0
    - openai>=1.68.0
    - fastmcp>=3.3.1
    - crawl4ai>=0.8.6
  patterns:
    - src/ layout with hatchling build backend
    - DATABASE_URL env var for all DB connections (no scattered PG* vars)
    - psycopg synchronous connect + context manager for one-shot scripts
    - register_vector(conn) before any vector column I/O
    - HNSW index using vector_cosine_ops for cosine distance queries
key_files:
  created:
    - pyproject.toml
    - .python-version
    - .env.example
    - .gitignore
    - uv.lock
    - src/anthropic_docs_mcp/__init__.py
    - src/anthropic_docs_mcp/db/__init__.py
    - src/anthropic_docs_mcp/db/schema.py
    - src/anthropic_docs_mcp/db/verify.py
    - src/anthropic_docs_mcp/crawler/__init__.py
    - src/anthropic_docs_mcp/server/__init__.py
  modified: []
decisions:
  - "Port 5433 used for anthropic-docs-pg (5432 occupied by prompt_master_db on this machine)"
  - "synchronous psycopg.connect() chosen for setup-db and verify-db (single-shot, no async needed)"
  - "numpy.random.default_rng(42) for deterministic test embedding in verify-db"
  - "unit-normalized embedding ensures cosine similarity is ~1.0 for same-vector round-trip"
metrics:
  duration_minutes: 7
  completed_date: "2026-05-25"
  tasks_completed: 3
  tasks_total: 3
  files_created: 11
  files_modified: 0
---

# Phase 1 Plan 1: Python project scaffold and pgvector walking skeleton Summary

pgvector container running on port 5433 with doc_chunks table (HNSW index, vector_cosine_ops), setup-db and verify-db entry points validated end-to-end.

## What Was Built

Bootstrapped the Anthropic Docs MCP project from an empty repository to a fully working pgvector database stack. The walking skeleton is complete: a developer can now run `uv run verify-db` and confirm the full infrastructure path works — Docker container, schema, HNSW index, embedding insert, cosine similarity query, and cleanup.

## Tasks Completed

| Task | Name | Commit | Key Files |
|------|------|--------|-----------|
| 1 | Scaffold Python project with uv and start pgvector Docker container | 80044ac | pyproject.toml, .env.example, .gitignore, uv.lock, src/ package skeleton |
| 2 | Create schema module and setup-db entry point | 069eaf0 | src/anthropic_docs_mcp/db/schema.py |
| 3 | Create verify-db smoke test proving end-to-end cosine similarity | b92dd93 | src/anthropic_docs_mcp/db/verify.py |

## Verification Results

All 6 plan verification checks passed:

1. `docker ps -f name=anthropic-docs-pg` — Status: Up
2. `uv run setup-db` (first run) — exits 0, prints confirmation
3. `uv run setup-db` (second run) — exits 0, idempotent
4. `uv run verify-db` — exits 0, prints "verify-db PASSED: insert, cosine query, and cleanup all succeeded"
5. `\d doc_chunks` — all 11 INFRA-03 columns present including `embedding vector(1536)`
6. `\di idx_doc_chunks_embedding` — HNSW index with `vector_cosine_ops` present

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Port conflict: used 5433 instead of 5432**
- **Found during:** Task 1
- **Issue:** Port 5432 was already bound by an existing `prompt_master_db` container (pgvector:pg16) on this developer machine.
- **Fix:** Started `anthropic-docs-pg` on host port 5433 (container internal port remains 5432). Updated `.env.example` to document `DATABASE_URL=postgresql://postgres:postgres@localhost:5433/docs`. All verification commands updated to use port 5433.
- **Files modified:** `.env.example`
- **Impact:** Functional equivalent — the plan's goal is satisfied. Future developers on machines without port conflict can use 5432 by updating their `.env` file.

### CLAUDE.md-driven additions

**2. [Rule 2 - Security] Added .gitignore with .env protection**
- **Found during:** Task 1 (threat model T-01-02 review)
- **Issue:** Threat model T-01-02 specifies mitigating `.env` committed to git. The plan's task 1 creates `.env.example` but did not explicitly list `.gitignore` in the files to create.
- **Fix:** Created `.gitignore` with `.env` entry plus standard Python/uv exclusions.
- **Files modified:** `.gitignore` (new file)
- **Commit:** 80044ac

## Success Criteria Verification

- [x] pgvector Docker container (anthropic-docs-pg) is running on localhost:5433
- [x] doc_chunks table has all 11 columns per INFRA-03: id, url, heading_path, page_title, content, section_depth, chunk_index, start_char, end_char, embedding vector(1536), crawled_at
- [x] HNSW index idx_doc_chunks_embedding exists on doc_chunks.embedding using vector_cosine_ops
- [x] uv run setup-db succeeds and is idempotent
- [x] uv run verify-db exits 0 with "PASSED" output
- [x] No test data remains in the table after verify-db completes
- [x] .env.example documents DATABASE_URL and OPENAI_API_KEY

## Known Stubs

| File | Stub | Reason |
|------|------|--------|
| src/anthropic_docs_mcp/crawler/__init__.py | `def main() -> None: raise NotImplementedError("Phase 2")` | Intentional — crawler is Phase 2 scope |
| src/anthropic_docs_mcp/server/__init__.py | `def main() -> None: raise NotImplementedError("Phase 3")` | Intentional — MCP server is Phase 3 scope |

These stubs are intentional placeholders. Phase 2 (INGEST-01 through INGEST-07) will implement the crawler module; Phase 3 (QUERY-01 through QUERY-05) will implement the server module.

## Threat Flags

No new security surface found beyond the threat model. T-01-02 mitigation (`.gitignore` with `.env` exclusion) was applied as a Rule 2 addition.

## Self-Check: PASSED

All created files exist on disk. All task commits (80044ac, 069eaf0, b92dd93) found in git log.
