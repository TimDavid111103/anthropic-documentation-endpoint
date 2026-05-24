<!-- GSD:project-start source:PROJECT.md -->
## Project

**Anthropic Docs MCP**

A local Python tool that crawls the full Anthropic documentation site, chunks content by heading, embeds each chunk via the OpenAI API, and stores embeddings in a pgvector-backed PostgreSQL instance running in Docker. A lightweight MCP server exposes a natural language query tool so Claude Code sessions can retrieve the most relevant doc chunks on demand. Everything launches with a single startup script — personal use, local-only.

**Core Value:** A Claude Code session can ask a natural language question and instantly get the most relevant Anthropic documentation chunks back as context.

### Constraints

- **Runtime**: Python 3.11+ throughout — best ecosystem for scraping, embeddings, and MCP
- **Embeddings**: OpenAI API (text-embedding-3-small) — requires OPENAI_API_KEY env var; incurs per-token cost on crawl/re-crawl
- **Database**: pgvector on Docker — requires Docker Desktop running on the dev machine
- **Scope**: Local-only — no network exposure, no multi-user, no auth layer
- **Chunking**: Heading-based — chunks follow document structure, not fixed token windows
<!-- GSD:project-end -->

<!-- GSD:stack-start source:research/STACK.md -->
## Technology Stack

## Recommended Stack
### Web Scraper
| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| crawl4ai | `>=0.8.6` | Crawl all pages under docs.anthropic.com, extract clean markdown | Designed specifically for LLM/RAG pipelines; outputs structured markdown directly; handles JS-rendered pages via Playwright; built-in `BFSDeepCrawlStrategy` for full-site crawls; `LXMLWebScrapingStrategy` is 10-20x faster than BeautifulSoup for large HTML; actively maintained (0.8.6 released 2026-03-24) |
### Embeddings
| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| openai | `>=1.68.0` | Generate embeddings via `text-embedding-3-small` | Official OpenAI Python SDK; built-in exponential backoff and retry on 429/5xx; both sync and async clients; strict types throughout |
- Output dimensions: 1536 (default) — use this; no dimension reduction needed at this scale
- Max input: 8,191 tokens per string
- Batch: pass a `list[str]` to `client.embeddings.create(input=[...])` — up to ~2,048 strings or ~300K total tokens per call (empirical; official per-string limit is 8,191 tokens)
- Retry: SDK retries 429 and >=500 automatically (default `max_retries=2`); increase to 5 for batch jobs
- Async: use `AsyncOpenAI` with `aiohttp` backend (`pip install openai[aiohttp]`) for concurrent batch embedding
### Database
| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| PostgreSQL + pgvector | Docker `pgvector/pgvector:pg17` (pgvector 0.8.2) | Store chunks, source URLs, and embedding vectors; nearest-neighbor query | Familiar Postgres semantics; ACID-compliant; HNSW index gives sub-millisecond query at this dataset size; pgvector 0.8.x supports iterative scan for filtered queries |
| psycopg | `>=3.2.10` | Python adapter for PostgreSQL | Modern async-native Postgres adapter; psycopg3 has first-class pgvector-python integration; connection pooling via `AsyncConnectionPool`; strict typing |
| pgvector (Python) | `>=0.4.2` | Register vector type with psycopg3; numpy array I/O | Provides `register_vector(conn)` which teaches psycopg3 to serialize/deserialize `vector` columns as numpy arrays automatically |
- At the expected dataset size (<5,000 chunks from docs.anthropic.com), HNSW builds in seconds and its recall does not degrade on inserts or re-crawls. IVFFlat requires data to be loaded before building and drifts in recall as rows are inserted post-build — a significant problem because re-crawl truncates and repopulates the table.
- Cosine similarity (`vector_cosine_ops`) is the correct metric for OpenAI embeddings (they are unit-normalized).
- At query time: `SET hnsw.ef_search = 40;` (default 40) is fine for this scale; raise to 100 if recall seems low.
# Insert
# Query
### MCP Server
| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| fastmcp | `>=3.3.1` | Expose `query_docs` tool via stdio transport to Claude Code | Far less boilerplate than official `mcp` SDK; `@mcp.tool` decorator with native Python type annotations and return types; automatic schema generation from type hints; `mcp.run()` handles stdio transport in one call; v3.3.1 is production-ready with tool timeouts, threadpool dispatch for sync functions, and OpenTelemetry tracing |
- The official `mcp` package (1.27.1) bundles FastMCP 1.0 as `mcp.server.fastmcp`. The standalone `fastmcp` package is ahead of that bundled version and receives updates independently.
- For a local tool with a single `query_docs` function, the ergonomic difference is significant: fastmcp needs ~15 lines; the low-level `mcp.server.Server` approach needs ~50+ lines with explicit stream wiring.
- The standalone fastmcp decorators return the original function unchanged, making them trivially testable without MCP infrastructure.
- No production features (auth, composition, proxy) are needed here, but using fastmcp now makes any future extension cost-free.
### Docker
| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| pgvector/pgvector | `pg17` (points to latest 0.8.2 bookworm for pg17) | Isolated PostgreSQL + pgvector instance | Official image from pgvector maintainers; multi-arch (amd64/arm64); no manual extension install needed; pg17 is the latest stable PostgreSQL at time of research |
### Project Management / Runtime
| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| uv | latest | Dependency management, virtual env, lock file | 10-100x faster than pip; `pyproject.toml`-native; `uv run` executes scripts with correct env; standard for new Python tooling in 2025 |
| Python | `>=3.11` | Runtime | Required by crawl4ai; `asyncio.TaskGroup` (3.11) enables clean concurrent embedding batches; matches project constraint |
## Project Structure
## Alternatives Considered
| Category | Recommended | Alternative | Why Not |
|----------|-------------|-------------|---------|
| Web scraper | crawl4ai | httpx + BeautifulSoup | Static HTML only, no JS; must write link discovery + markdown conversion manually |
| Web scraper | crawl4ai | Scrapy | Callback-spider model is over-engineered for this single-site use case; no native LLM-ready output |
| MCP framework | fastmcp | official `mcp` package | Bundled FastMCP 1.0 is behind standalone; ~50 lines of boilerplate vs ~15; harder to test |
| Vector index | HNSW | IVFFlat | IVFFlat recall drifts after inserts; requires pre-loaded data to build; wrong fit for re-crawl workflow |
| DB adapter | psycopg3 | psycopg2 | psycopg2 is in maintenance mode; no async; no modern type system; psycopg3 is the stated successor |
| Package manager | uv | pip / poetry | pip has no lockfile; poetry is slower and more complex; uv is the 2025 standard for new projects |
## Installation
# Create project and install deps with uv
# Download Playwright/Chromium browser binary used by crawl4ai
## Confidence Assessment
| Area | Confidence | Sources |
|------|------------|---------|
| crawl4ai version + deep crawl API | HIGH | Context7 /unclecode/crawl4ai (3,488 snippets); PyPI 0.8.6 confirmed |
| OpenAI SDK embeddings API | HIGH | Context7 /openai/openai-python; official API docs |
| OpenAI batch limits | MEDIUM | Empirical community reports; 8,191 token per-string limit is official; 2,048 string / 300K token batch limits are community-reported |
| psycopg3 version + async pattern | HIGH | Context7 /websites/psycopg_psycopg3 (1,223 snippets); PyPI 3.3.4 confirmed |
| pgvector schema + HNSW index syntax | HIGH | Context7 /pgvector/pgvector official README; multiple secondary sources agree |
| pgvector-python psycopg3 integration | HIGH | Context7 /pgvector/pgvector-python official README |
| fastmcp vs official mcp SDK | HIGH | Context7 /prefecthq/fastmcp; official gofastmcp.com upgrade docs; PyPI 3.3.1 confirmed |
| Docker image tag | HIGH | Docker Hub pgvector/pgvector tags page confirmed pg17 / 0.8.2 |
| HNSW vs IVFFlat recommendation | HIGH | pgvector official docs + multiple independent analyses agree |
| uv project structure | HIGH | Official astral.sh/uv docs |
## Sources
- crawl4ai docs: https://github.com/unclecode/crawl4ai (Context7 /unclecode/crawl4ai)
- crawl4ai PyPI: https://pypi.org/project/Crawl4AI/
- OpenAI Python SDK: https://github.com/openai/openai-python (Context7 /openai/openai-python)
- psycopg3 docs: https://www.psycopg.org/psycopg3/docs/ (Context7 /websites/psycopg_psycopg3)
- pgvector: https://github.com/pgvector/pgvector (Context7 /pgvector/pgvector)
- pgvector-python: https://github.com/pgvector/pgvector-python (Context7 /pgvector/pgvector-python)
- fastmcp: https://gofastmcp.com (Context7 /prefecthq/fastmcp)
- fastmcp upgrade guide: https://gofastmcp.com/getting-started/upgrading/from-mcp-sdk
- official MCP Python SDK: https://github.com/modelcontextprotocol/python-sdk (Context7 /modelcontextprotocol/python-sdk)
- pgvector Docker Hub: https://hub.docker.com/r/pgvector/pgvector/tags
- HNSW vs IVFFlat analysis: https://dev.to/philip_mcclarence_2ef9475/ivfflat-vs-hnsw-in-pgvector-which-index-should-you-use-305p
- uv docs: https://docs.astral.sh/uv/
<!-- GSD:stack-end -->

<!-- GSD:conventions-start source:CONVENTIONS.md -->
## Conventions

Conventions not yet established. Will populate as patterns emerge during development.
<!-- GSD:conventions-end -->

<!-- GSD:architecture-start source:ARCHITECTURE.md -->
## Architecture

Architecture not yet mapped. Follow existing patterns found in the codebase.
<!-- GSD:architecture-end -->

<!-- GSD:skills-start source:skills/ -->
## Project Skills

No project skills found. Add skills to any of: `.claude/skills/`, `.agents/skills/`, `.cursor/skills/`, `.github/skills/`, or `.codex/skills/` with a `SKILL.md` index file.
<!-- GSD:skills-end -->

<!-- GSD:workflow-start source:GSD defaults -->
## GSD Workflow Enforcement

Before using Edit, Write, or other file-changing tools, start work through a GSD command so planning artifacts and execution context stay in sync.

Use these entry points:
- `/gsd-quick` for small fixes, doc updates, and ad-hoc tasks
- `/gsd-debug` for investigation and bug fixing
- `/gsd-execute-phase` for planned phase work

Do not make direct repo edits outside a GSD workflow unless the user explicitly asks to bypass it.
<!-- GSD:workflow-end -->



<!-- GSD:profile-start -->
## Developer Profile

> Profile not yet configured. Run `/gsd-profile-user` to generate your developer profile.
> This section is managed by `generate-claude-profile` -- do not edit manually.
<!-- GSD:profile-end -->
