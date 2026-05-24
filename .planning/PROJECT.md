# Anthropic Docs MCP

## What This Is

A local Python tool that crawls the full Anthropic documentation site, chunks content by heading, embeds each chunk via the OpenAI API, and stores embeddings in a pgvector-backed PostgreSQL instance running in Docker. A lightweight MCP server exposes a natural language query tool so Claude Code sessions can retrieve the most relevant doc chunks on demand. Everything launches with a single startup script — personal use, local-only.

## Core Value

A Claude Code session can ask a natural language question and instantly get the most relevant Anthropic documentation chunks back as context.

## Requirements

### Validated

(None yet — ship to validate)

### Active

- [ ] Scraper crawls all pages under docs.anthropic.com and extracts clean text content
- [ ] Content is chunked at heading boundaries (h1/h2/h3), preserving source URL and heading path per chunk
- [ ] Each chunk is embedded via the OpenAI embeddings API (text-embedding-3-small) and stored in pgvector
- [ ] pgvector runs in a Docker container; all other components run natively
- [ ] MCP server exposes a `query_docs` tool accepting a natural language string and returning top-k relevant chunks with source URLs
- [ ] Re-crawl and re-embed can be triggered manually via a single CLI command
- [ ] A startup script launches the Docker container and MCP server in one command, ready for a Claude Code session

### Out of Scope

- Auth / API keys for the MCP server — local-only, no security surface needed
- Multi-user support — single developer tool
- Remote hosting or deployment — runs entirely on localhost
- Scheduled / automatic re-crawl — manual refresh on demand
- Non-Anthropic documentation sources — scoped to docs.anthropic.com only
- Semantic or fixed-size chunking strategies — heading-based only for v1

## Context

- Target site: docs.anthropic.com (full crawl — all sections including API reference, Claude Code, SDK guides, model docs)
- Stack: Python throughout — httpx or crawl4ai for scraping, OpenAI SDK for embeddings, psycopg for pgvector writes, fastmcp or mcp-python-sdk for the MCP server
- pgvector runs as a Docker container (pgvector/pgvector image); the rest of the stack runs as native Python processes
- Startup script needs to: start Docker container if not running, wait for readiness, then launch the MCP server
- OpenAI API key required at runtime for embedding generation — not fully offline
- Claude Code connects to the MCP server via stdio or SSE transport

## Constraints

- **Runtime**: Python 3.11+ throughout — best ecosystem for scraping, embeddings, and MCP
- **Embeddings**: OpenAI API (text-embedding-3-small) — requires OPENAI_API_KEY env var; incurs per-token cost on crawl/re-crawl
- **Database**: pgvector on Docker — requires Docker Desktop running on the dev machine
- **Scope**: Local-only — no network exposure, no multi-user, no auth layer
- **Chunking**: Heading-based — chunks follow document structure, not fixed token windows

## Key Decisions

| Decision | Rationale | Outcome |
|----------|-----------|---------|
| OpenAI embeddings over local model | User preference; higher quality than sentence-transformers with minimal setup | — Pending |
| pgvector over Chroma/SQLite-vec | User preference; familiar Postgres semantics, Docker isolates the DB process | — Pending |
| Just the DB in Docker, rest native | Simpler than full Compose stack; scraper/MCP server easier to debug as native processes | — Pending |
| Heading-based chunking | Preserves semantic meaning natural to docs; avoids splitting mid-concept | — Pending |
| Manual re-crawl only | Simpler; docs don't change hourly; user controls when to refresh | — Pending |

## Evolution

This document evolves at phase transitions and milestone boundaries.

**After each phase transition** (via `/gsd-transition`):
1. Requirements invalidated? → Move to Out of Scope with reason
2. Requirements validated? → Move to Validated with phase reference
3. New requirements emerged? → Add to Active
4. Decisions to log? → Add to Key Decisions
5. "What This Is" still accurate? → Update if drifted

**After each milestone** (via `/gsd-complete-milestone`):
1. Full review of all sections
2. Core Value check — still the right priority?
3. Audit Out of Scope — reasons still valid?
4. Update Context with current state

---
*Last updated: 2026-05-24 after initialization*
