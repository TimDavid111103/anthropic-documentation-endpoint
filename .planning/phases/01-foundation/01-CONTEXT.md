# Phase 1: Foundation - Context

**Gathered:** 2026-05-24
**Status:** Ready for planning

<domain>
## Phase Boundary

Bootstrap the Python project (uv, pyproject.toml, package skeleton) and get pgvector running in Docker with the `doc_chunks` table and HNSW index fully initialized — so Phase 2 can immediately start writing chunks without any schema or environment setup.

Deliverables:
- `pyproject.toml` with all v1 dependencies declared
- Python package structure (all 4 phases' modules as stubs)
- Docker container running `pgvector/pgvector:pg17`
- `doc_chunks` table with full schema (INFRA-03 columns) and HNSW index (`vector_cosine_ops`)
- Migration script callable as `uv run setup-db`
- Smoke test callable as `uv run verify-db` that inserts a test row and retrieves it by cosine similarity

</domain>

<decisions>
## Implementation Decisions

### Project Layout
- **D-01:** Use `src/` layout with package `src/anthropic_docs_mcp/`. Submodules: `db/` (schema, connection pool), `crawler/` (stub for Phase 2), `server/` (stub for Phase 3). This is the modern uv/Python standard and cleanly separates source from project config files.
- **D-02:** Entry points declared in `pyproject.toml` `[project.scripts]`: `setup-db`, `verify-db`, `ingest-docs` (Phase 2), `query-server` (Phase 3). All called via `uv run <name>`.

### Docker Invocation
- **D-03:** No `docker-compose.yml`. Use `docker run` directly — matches the "simpler than full Compose stack" decision in PROJECT.md. Container name: `anthropic-docs-pg`. Start command: `docker run -d --name anthropic-docs-pg -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=docs -p 5432:5432 pgvector/pgvector:pg17`. Idempotent: check `docker ps -q -f name=anthropic-docs-pg` before running; skip if already up.

### Migration Entry Point
- **D-04:** `uv run setup-db` runs the schema migration. Implemented as a Python function in `src/anthropic_docs_mcp/db/schema.py` with a `__main__` block. Migration is fully idempotent: `CREATE TABLE IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`. Phase 4's `start.sh` will call `uv run setup-db` after polling `pg_isready`.

### Smoke Test
- **D-05:** `uv run verify-db` validates the Phase 1 success criteria. It inserts one synthetic chunk with a random 1536-dim embedding, queries by cosine similarity, asserts the inserted row is returned as the top result, then deletes the test row. Exits 0 on success, non-zero on failure. No pytest dependency — pure Python script callable from terminal or CI.

### Connection Configuration
- **D-06:** Single `DATABASE_URL` env var (e.g., `postgresql://postgres:postgres@localhost:5432/docs`). psycopg3 accepts this natively. `.env.example` documents it. All Python modules read from this one var — no scattered `PG*` vars.

### Claude's Discretion
- Specific uv/pyproject.toml structure and `[build-system]` settings
- Exact psycopg3 connection pool configuration for Phase 1 (single connection is fine for setup/verify)
- Whether to use `numpy` arrays or plain lists for the synthetic embedding in `verify-db`

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Requirements
- `.planning/REQUIREMENTS.md` — INFRA-01, INFRA-02, INFRA-03 fully define the container, index, and schema. All column names, types, and index parameters come from here.
- `.planning/ROADMAP.md` §Phase 1 — Success criteria define the 4 checkpoints that must pass (container healthy, table exists, HNSW index present, test row insert+retrieve).

### Project Decisions
- `.planning/PROJECT.md` §Technology Stack — Pinned versions for all dependencies: `pgvector/pgvector:pg17`, `psycopg>=3.2.10`, `pgvector>=0.4.2`, `openai>=1.68.0`, `fastmcp>=3.3.1`, `crawl4ai>=0.8.6`, Python 3.11+, uv.
- `.planning/PROJECT.md` §Key Decisions — Rationale for Docker isolation strategy, HNSW vs IVFFlat choice, cosine similarity metric.
- `CLAUDE.md` §Technology Stack — Full dependency table with version pins and rationale. HNSW index syntax, psycopg3 + pgvector-python integration pattern, `register_vector(conn)` call.

### External Docs (via CLAUDE.md research)
- pgvector schema: `CREATE EXTENSION vector; CREATE INDEX ... USING hnsw (embedding vector_cosine_ops);`
- psycopg3 + pgvector-python: `from pgvector.psycopg import register_vector; await register_vector(conn)`
- uv project init: `uv init`, `uv add <dep>`, `uv run <script>`

</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- None yet — project has no source code. This is the bootstrap phase.

### Established Patterns
- uv is the only package manager (per CLAUDE.md). Do not use pip, poetry, or conda.
- All imports at top of file (per global CLAUDE.md rules).
- Strict typing everywhere — use `psycopg.AsyncConnection`, not generic `Any`.
- No default parameter values — make all parameters explicit.
- Prefer pure functions; only use classes for DB connection wrappers (the "connector" exception in global rules).

### Integration Points
- `src/anthropic_docs_mcp/db/schema.py` — Phase 2 (ingestion) calls `setup-db` implicitly via `start.sh`; directly imports connection helpers for chunk writes.
- `src/anthropic_docs_mcp/db/` — Phase 3 (MCP server) imports the same connection pool for query reads.
- `pyproject.toml` `[project.scripts]` — Phase 4's `start.sh` calls `uv run setup-db` and eventually `uv run query-server`.

</code_context>

<specifics>
## Specific Ideas

- User did not discuss — all decisions are Claude's discretion per the "no discussion, execute" response.
- Key reference from PROJECT.md: pgvector-python's `register_vector(conn)` must be called after connecting so psycopg3 knows how to serialize/deserialize `vector` columns as numpy arrays.
- CLAUDE.md notes `SET hnsw.ef_search = 40;` is the default at query time (fine for this scale).

</specifics>

<deferred>
## Deferred Ideas

None — discussion stayed within phase scope.

</deferred>

---

*Phase: 1-Foundation*
*Context gathered: 2026-05-24*
