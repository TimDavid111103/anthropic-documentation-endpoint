# Technology Stack

**Project:** Anthropic Docs MCP
**Researched:** 2026-05-24
**Overall confidence:** HIGH (all major decisions verified via Context7 + official docs + PyPI)

---

## Recommended Stack

### Web Scraper

| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| crawl4ai | `>=0.8.6` | Crawl all pages under docs.anthropic.com, extract clean markdown | Designed specifically for LLM/RAG pipelines; outputs structured markdown directly; handles JS-rendered pages via Playwright; built-in `BFSDeepCrawlStrategy` for full-site crawls; `LXMLWebScrapingStrategy` is 10-20x faster than BeautifulSoup for large HTML; actively maintained (0.8.6 released 2026-03-24) |

crawl4ai uses Playwright under the hood. Run `crawl4ai-download-models` after install to fetch the browser binaries.

**Why not httpx + BeautifulSoup:** httpx fetches static HTML only — it cannot handle JavaScript-rendered navigation or lazy-loaded content that modern documentation sites use. You would also have to write your own link discovery, domain filtering, and markdown conversion. crawl4ai gives all of this for free.

**Why not Scrapy:** Scrapy is optimized for structured data extraction at scale, not LLM-ready markdown output. Its callback/spider model adds complexity that provides no benefit here. Zero native support for JS-rendered pages without a separate Splash/Playwright plugin.

**Why not Playwright alone:** Playwright without crawl4ai means writing link discovery, deduplication, depth control, and HTML-to-markdown conversion from scratch.

---

### Embeddings

| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| openai | `>=1.68.0` | Generate embeddings via `text-embedding-3-small` | Official OpenAI Python SDK; built-in exponential backoff and retry on 429/5xx; both sync and async clients; strict types throughout |

**Model:** `text-embedding-3-small`
- Output dimensions: 1536 (default) — use this; no dimension reduction needed at this scale
- Max input: 8,191 tokens per string
- Batch: pass a `list[str]` to `client.embeddings.create(input=[...])` — up to ~2,048 strings or ~300K total tokens per call (empirical; official per-string limit is 8,191 tokens)
- Retry: SDK retries 429 and >=500 automatically (default `max_retries=2`); increase to 5 for batch jobs
- Async: use `AsyncOpenAI` with `aiohttp` backend (`pip install openai[aiohttp]`) for concurrent batch embedding

**Practical batching pattern:**

```python
from openai import AsyncOpenAI

client = AsyncOpenAI(max_retries=5)

async def embed_batch(texts: list[str]) -> list[list[float]]:
    response = await client.embeddings.create(
        model="text-embedding-3-small",
        input=texts,
    )
    return [item.embedding for item in response.data]
```

Split into chunks of 500 strings to stay safely under total-token limits when chunk texts are longer.

---

### Database

| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| PostgreSQL + pgvector | Docker `pgvector/pgvector:pg17` (pgvector 0.8.2) | Store chunks, source URLs, and embedding vectors; nearest-neighbor query | Familiar Postgres semantics; ACID-compliant; HNSW index gives sub-millisecond query at this dataset size; pgvector 0.8.x supports iterative scan for filtered queries |
| psycopg | `>=3.2.10` | Python adapter for PostgreSQL | Modern async-native Postgres adapter; psycopg3 has first-class pgvector-python integration; connection pooling via `AsyncConnectionPool`; strict typing |
| pgvector (Python) | `>=0.4.2` | Register vector type with psycopg3; numpy array I/O | Provides `register_vector(conn)` which teaches psycopg3 to serialize/deserialize `vector` columns as numpy arrays automatically |

**Schema design:**

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE doc_chunks (
    id         BIGSERIAL PRIMARY KEY,
    url        TEXT      NOT NULL,
    heading    TEXT      NOT NULL,  -- full heading path, e.g. "API Reference > Messages > Request Body"
    content    TEXT      NOT NULL,
    embedding  vector(1536) NOT NULL,
    crawled_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- HNSW index — best default for datasets under ~10M vectors with active writes
CREATE INDEX ON doc_chunks USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);
```

**HNSW vs IVFFlat decision:** Use HNSW.
- At the expected dataset size (<5,000 chunks from docs.anthropic.com), HNSW builds in seconds and its recall does not degrade on inserts or re-crawls. IVFFlat requires data to be loaded before building and drifts in recall as rows are inserted post-build — a significant problem because re-crawl truncates and repopulates the table.
- Cosine similarity (`vector_cosine_ops`) is the correct metric for OpenAI embeddings (they are unit-normalized).
- At query time: `SET hnsw.ef_search = 40;` (default 40) is fine for this scale; raise to 100 if recall seems low.

**psycopg3 + pgvector-python wiring:**

```python
import psycopg
from pgvector.psycopg import register_vector

conn = psycopg.connect(dsn)
register_vector(conn)

# Insert
conn.execute(
    "INSERT INTO doc_chunks (url, heading, content, embedding) VALUES (%s, %s, %s, %s)",
    (url, heading, content, embedding_array),
)

# Query
rows = conn.execute(
    "SELECT url, heading, content FROM doc_chunks "
    "ORDER BY embedding <=> %s LIMIT %s",
    (query_embedding, top_k),
).fetchall()
```

The `<=>` operator is cosine distance (lower = more similar). Use `<->` for L2 distance instead if switching metrics.

---

### MCP Server

| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| fastmcp | `>=3.3.1` | Expose `query_docs` tool via stdio transport to Claude Code | Far less boilerplate than official `mcp` SDK; `@mcp.tool` decorator with native Python type annotations and return types; automatic schema generation from type hints; `mcp.run()` handles stdio transport in one call; v3.3.1 is production-ready with tool timeouts, threadpool dispatch for sync functions, and OpenTelemetry tracing |

**fastmcp vs official `mcp` package:**
- The official `mcp` package (1.27.1) bundles FastMCP 1.0 as `mcp.server.fastmcp`. The standalone `fastmcp` package is ahead of that bundled version and receives updates independently.
- For a local tool with a single `query_docs` function, the ergonomic difference is significant: fastmcp needs ~15 lines; the low-level `mcp.server.Server` approach needs ~50+ lines with explicit stream wiring.
- The standalone fastmcp decorators return the original function unchanged, making them trivially testable without MCP infrastructure.
- No production features (auth, composition, proxy) are needed here, but using fastmcp now makes any future extension cost-free.

**Minimal server pattern:**

```python
from fastmcp import FastMCP

mcp = FastMCP("anthropic-docs")

@mcp.tool
def query_docs(query: str, top_k: int = 5) -> list[dict]:
    """Search the Anthropic documentation for the most relevant chunks."""
    # ... db query ...
    return [{"url": row.url, "heading": row.heading, "content": row.content} for row in rows]

if __name__ == "__main__":
    mcp.run()  # stdio transport by default
```

Claude Code connects via `claude mcp add` with `command: python path/to/server.py`.

---

### Docker

| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| pgvector/pgvector | `pg17` (points to latest 0.8.2 bookworm for pg17) | Isolated PostgreSQL + pgvector instance | Official image from pgvector maintainers; multi-arch (amd64/arm64); no manual extension install needed; pg17 is the latest stable PostgreSQL at time of research |

**Docker run command:**

```bash
docker run -d \
  --name anthropic-docs-db \
  -e POSTGRES_PASSWORD=postgres \
  -e POSTGRES_DB=docs \
  -p 5432:5432 \
  pgvector/pgvector:pg17
```

**Readiness wait pattern (startup script):**

```bash
until docker exec anthropic-docs-db pg_isready -U postgres -q; do
  sleep 0.5
done
```

Do not use `sleep 5` fixed waits — pg_isready polls correctly and exits as soon as Postgres accepts connections. This avoids flaky startup on slower machines.

---

### Project Management / Runtime

| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| uv | latest | Dependency management, virtual env, lock file | 10-100x faster than pip; `pyproject.toml`-native; `uv run` executes scripts with correct env; standard for new Python tooling in 2025 |
| Python | `>=3.11` | Runtime | Required by crawl4ai; `asyncio.TaskGroup` (3.11) enables clean concurrent embedding batches; matches project constraint |

---

## Project Structure

```
anthropic-documentation-endpoint/
├── pyproject.toml          # all dependencies declared here
├── uv.lock
├── .env.example            # OPENAI_API_KEY, POSTGRES_DSN
├── start.sh                # docker start → readiness wait → launch MCP server
├── src/
│   └── anthropic_docs/
│       ├── __init__.py
│       ├── crawl.py        # crawl4ai site crawler; outputs list[Chunk]
│       ├── embed.py        # openai batch embedder; inputs list[str], outputs list[vector]
│       ├── db.py           # psycopg3 + pgvector; schema creation, upsert, query
│       ├── ingest.py       # CLI entrypoint: crawl → embed → store
│       └── server.py       # fastmcp server; query_docs tool
└── .planning/
    └── ...
```

**CLI entrypoint via pyproject.toml:**

```toml
[project.scripts]
ingest-docs = "anthropic_docs.ingest:main"
```

Run with `uv run ingest-docs` after `uv sync`.

---

## Alternatives Considered

| Category | Recommended | Alternative | Why Not |
|----------|-------------|-------------|---------|
| Web scraper | crawl4ai | httpx + BeautifulSoup | Static HTML only, no JS; must write link discovery + markdown conversion manually |
| Web scraper | crawl4ai | Scrapy | Callback-spider model is over-engineered for this single-site use case; no native LLM-ready output |
| MCP framework | fastmcp | official `mcp` package | Bundled FastMCP 1.0 is behind standalone; ~50 lines of boilerplate vs ~15; harder to test |
| Vector index | HNSW | IVFFlat | IVFFlat recall drifts after inserts; requires pre-loaded data to build; wrong fit for re-crawl workflow |
| DB adapter | psycopg3 | psycopg2 | psycopg2 is in maintenance mode; no async; no modern type system; psycopg3 is the stated successor |
| Package manager | uv | pip / poetry | pip has no lockfile; poetry is slower and more complex; uv is the 2025 standard for new projects |

---

## Installation

```bash
# Create project and install deps with uv
uv init anthropic-documentation-endpoint
cd anthropic-documentation-endpoint

uv add \
  "crawl4ai>=0.8.6" \
  "openai[aiohttp]>=1.68.0" \
  "psycopg[binary,pool]>=3.2.10" \
  "pgvector>=0.4.2" \
  "fastmcp>=3.3.1"

# Download Playwright/Chromium browser binary used by crawl4ai
uv run crawl4ai-download-models
```

No dev dependencies are required for this tool-only project beyond what uv provides natively.

---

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

---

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
