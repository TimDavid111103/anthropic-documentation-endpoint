# Walking Skeleton -- Anthropic Docs MCP

**Phase:** 1
**Generated:** 2026-05-25

## Capability Proven End-to-End

> A developer runs `uv run verify-db` and sees a green pass confirming that a pgvector-backed PostgreSQL container is running, the `doc_chunks` table exists with the correct schema, and an HNSW index enables cosine similarity queries on 1536-dimensional embeddings.

## Architectural Decisions

| Decision | Choice | Rationale |
|---|---|---|
| Package manager | uv | 10-100x faster than pip; pyproject.toml-native; `uv run` executes scripts with correct env; standard for new Python tooling |
| Database | pgvector/pgvector:pg17 via Docker | Official pgvector image; multi-arch; pg17 latest stable; no manual extension install |
| DB adapter | psycopg>=3.2.10 + pgvector>=0.4.2 | Modern async-native Postgres adapter; first-class pgvector-python integration; `register_vector(conn)` enables numpy array I/O |
| Container strategy | `docker run` (no Compose) | Single container, simpler than full Compose stack; matches PROJECT.md decision |
| Vector metric | cosine similarity (vector_cosine_ops) | OpenAI embeddings are unit-normalized; cosine is the correct distance metric |
| Index | HNSW | Recall does not degrade on inserts; builds in seconds at <5K chunks; correct fit for TRUNCATE + repopulate re-crawl workflow |
| Project layout | src/ layout with `src/anthropic_docs_mcp/` | Modern uv/Python standard; cleanly separates source from project config |
| Entry points | pyproject.toml `[project.scripts]` | `uv run setup-db`, `uv run verify-db`, `uv run ingest-docs`, `uv run query-server` |
| Connection config | Single `DATABASE_URL` env var | psycopg3 accepts this natively; avoids scattered PG* vars |

## Stack Touched in Phase 1

- [ ] Project scaffold (uv init, pyproject.toml, package skeleton with stubs)
- [ ] Docker container (pgvector/pgvector:pg17 running and healthy)
- [ ] Schema (doc_chunks table with all required columns)
- [ ] Index (HNSW on embedding column using vector_cosine_ops)
- [ ] Smoke test (uv run verify-db passes: insert + cosine similarity query)

## Out of Scope (Deferred to Later Slices)

- Web crawling (Phase 2)
- Embedding generation (Phase 2)
- MCP server (Phase 3)
- start.sh launcher (Phase 4)
- Connection pooling (not needed for setup/verify -- single connection is sufficient)
- Async patterns (setup-db and verify-db are synchronous one-shot scripts)

## Subsequent Slice Plan

Each later phase adds one vertical slice on top of this skeleton without altering its architectural decisions:

- Phase 2: Developer runs `uv run ingest-docs` and docs.anthropic.com is crawled, chunked, embedded, and stored in pgvector
- Phase 3: Developer calls `query_docs("how do I use tool use?")` via Claude Code and gets ranked doc chunks back
- Phase 4: Developer runs `./start.sh` and everything launches with one command; `claude mcp add` command is printed
