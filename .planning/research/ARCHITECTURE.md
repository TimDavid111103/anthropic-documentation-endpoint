# Architecture Patterns: Local RAG Pipeline + MCP Server

**Domain:** Local documentation RAG pipeline with MCP query interface
**Researched:** 2026-05-24
**Confidence:** HIGH (pgvector and FastMCP sourced from Context7 official docs; transport patterns verified from official MCP/FastMCP documentation)

---

## System Overview

Two distinct phases with entirely different runtime characteristics:

**Ingestion (offline, CLI-triggered):** URL crawl → HTML parse → heading-based chunks → OpenAI embed → pgvector write

**Query (online, MCP-triggered):** Natural language query → OpenAI embed → cosine similarity search → ranked chunks returned as text

These phases share only the database. They must never block each other at the code level — the ingestion pipeline is a standalone CLI script; the MCP server is a long-running process that only reads.

---

## Component Breakdown

### 1. Scraper

**Responsibility:** Crawl `docs.anthropic.com`, fetch every page, return clean HTML per URL.

**Inputs:** Seed URL (docs.anthropic.com), optional URL filter/allowlist
**Outputs:** Iterator of `(url: str, html: str)` pairs

**Boundaries:**
- Does NOT parse structure — just delivers raw HTML + source URL
- Does NOT follow external links — stays within docs.anthropic.com domain
- Does NOT store anything — hands off to chunker immediately or collects into a list

**Library:** `httpx` (sync or async) for HTTP fetching. `BeautifulSoup` or `crawl4ai` for page discovery via sitemap or link traversal. `crawl4ai` is the more capable option if JavaScript-rendered content is needed; `httpx` + `BeautifulSoup` is sufficient for static HTML docs.

---

### 2. Chunker

**Responsibility:** Parse HTML for one page, split at heading boundaries (h1/h2/h3), return structured chunks preserving source URL and heading path.

**Inputs:** `(url: str, html: str)`
**Outputs:** List of `Chunk` structs (see below)

```python
# Canonical data structure — define this first
from dataclasses import dataclass

@dataclass
class Chunk:
    url: str           # source page URL
    heading_path: str  # e.g. "Installation > macOS > Using Homebrew"
    content: str       # the text content under this heading
    chunk_index: int   # position within the page (0-based)
```

**Boundaries:**
- Does NOT call the embedding API — pure text transformation
- Does NOT touch the database
- Produces one `Chunk` per heading section; a single page may produce 5–30 chunks

**Implementation note:** Walk the parsed DOM, tracking the current heading stack. When a new heading is encountered, close the previous chunk and open a new one. Use BeautifulSoup's `.find_all(['h1','h2','h3','p','li','code'])` pattern. Attach all text nodes following a heading to that heading's chunk until the next heading is encountered.

---

### 3. Embedder

**Responsibility:** Take a list of `Chunk` objects, call OpenAI embeddings API in batches, return `EmbeddedChunk` structs ready for DB write.

**Inputs:** `list[Chunk]`
**Outputs:** `list[EmbeddedChunk]`

```python
@dataclass
class EmbeddedChunk:
    url: str
    heading_path: str
    content: str
    chunk_index: int
    embedding: list[float]   # 1536-dimensional for text-embedding-3-small
```

**Boundaries:**
- Does NOT touch the database — purely transforms Chunk → EmbeddedChunk
- Batches calls to OpenAI API (`input` accepts a list of strings per request, max 2048 inputs)
- Model: `text-embedding-3-small` → 1536 dimensions
- Raises on API error (with retry up to N attempts before re-raising last error)

---

### 4. Vector Store (pgvector / PostgreSQL)

**Responsibility:** Persist embedded chunks; serve cosine similarity queries.

**Runs as:** Docker container (`pgvector/pgvector:pg17` image)

**Schema:**

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE doc_chunks (
    id            bigserial PRIMARY KEY,
    url           text        NOT NULL,
    heading_path  text        NOT NULL,
    content       text        NOT NULL,
    chunk_index   integer     NOT NULL,
    embedding     vector(1536) NOT NULL,
    crawled_at    timestamptz NOT NULL DEFAULT now()
);

-- HNSW index with cosine distance — best for text-embedding-3-small
-- Build before data is present is fine with HNSW (unlike IVFFlat)
CREATE INDEX idx_doc_chunks_embedding
    ON doc_chunks
    USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);
```

**Index choice rationale (HIGH confidence, from pgvector docs):**
- HNSW: better query recall, lower latency, can be created before rows exist. Preferred for a collection that will be fully rebuilt on re-crawl.
- IVFFlat: requires data to exist before building, lower memory during build. Not needed here.
- Cosine ops (`vector_cosine_ops`) matches the distance metric used at query time (`<=>` operator). OpenAI embedding docs recommend cosine similarity for `text-embedding-3-small`.

**Query pattern:**

```sql
SELECT
    url,
    heading_path,
    content,
    1 - (embedding <=> $1::vector) AS similarity
FROM doc_chunks
ORDER BY embedding <=> $1::vector
LIMIT $2;
```

**Python adapter registration (psycopg3):**

```python
from pgvector.psycopg import register_vector
import psycopg

conn = psycopg.connect(dsn)
register_vector(conn)
# Now list[float] inserts as vector type automatically
```

**Write path (ingestion):** `TRUNCATE doc_chunks` on re-crawl → batch `INSERT` in chunks of ~100 rows per execute_many call.

**Read path (MCP server):** Single parameterized SELECT with cosine distance ordering.

---

### 5. MCP Server

**Responsibility:** Accept a natural language query from Claude Code, embed it, run similarity search, return ranked chunks as structured text.

**Transport:** stdio — Claude Code spawns the server as a subprocess per session. No HTTP port, no auth surface, no persistent process between sessions. This is the standard pattern for all local Claude Code MCP integrations. (SSE is deprecated as of early 2026; HTTP/streamable is for remote servers only.)

**Tool definition:**

```python
from fastmcp import FastMCP, Context
from fastmcp.server.lifespan import lifespan

@lifespan
async def app_lifespan(server):
    conn = await psycopg.AsyncConnection.connect(dsn)
    await register_vector_async(conn)
    try:
        yield {"db": conn}
    finally:
        await conn.close()

mcp = FastMCP("anthropic-docs", lifespan=app_lifespan)

@mcp.tool
async def query_docs(query: str, top_k: int, ctx: Context) -> str:
    """Search Anthropic documentation and return the most relevant chunks."""
    conn = ctx.lifespan_context["db"]
    embedding = await embed_text(query)  # OpenAI API call
    rows = await conn.fetch(SIMILARITY_SQL, embedding, top_k)
    return format_chunks(rows)

if __name__ == "__main__":
    mcp.run()  # stdio transport by default
```

**Return format:** Plain text, one chunk per section, each prefixed with source URL and heading path. The MCP protocol wraps this in `content[{type: "text", text: ...}]`.

**Lifespan pattern:** Use FastMCP's `@lifespan` decorator to open the DB connection once at server start and share it via `ctx.lifespan_context`. This avoids reconnecting on every tool call.

---

## Data Flow

### Ingestion Path (URL → queryable vector)

```
docs.anthropic.com
       |
       v
  [Scraper]
  httpx GET each page URL
  returns (url, raw_html)
       |
       v
  [Chunker]
  parse HTML, split at h1/h2/h3 boundaries
  returns list[Chunk(url, heading_path, content, chunk_index)]
       |
       v
  [Embedder]
  batch POST to OpenAI text-embedding-3-small
  returns list[EmbeddedChunk(..., embedding: list[float])]
       |
       v
  [pgvector DB]
  TRUNCATE doc_chunks
  batch INSERT rows
  HNSW index auto-maintained
```

### Query Path (natural language → ranked chunks)

```
Claude Code session
       |  (MCP tool call: query_docs(query="...", top_k=5))
       v
  [MCP Server] (stdio subprocess)
  embed query via OpenAI text-embedding-3-small
       |
       v
  [pgvector DB]
  SELECT ... ORDER BY embedding <=> $query_vector LIMIT top_k
       |
       v
  [MCP Server]
  format rows as text (url + heading_path + content per chunk)
       |
       v
  Claude Code session
  (receives top-k chunks as tool result text)
```

---

## Startup Sequence

The startup script (`start.sh` or `start.py`) must orchestrate:

```
1. docker run -d --name pgvector-docs \
       -e POSTGRES_PASSWORD=... \
       -p 5432:5432 \
       pgvector/pgvector:pg17
   (skip if container already running: `docker ps --filter name=pgvector-docs`)

2. Wait for readiness:
   until docker exec pgvector-docs pg_isready -U postgres; do sleep 1; done

3. Run DB migration (idempotent):
   python -m scripts.init_db
   (CREATE EXTENSION IF NOT EXISTS vector; CREATE TABLE IF NOT EXISTS doc_chunks ...)

4. Print "Ready. Add to Claude Code MCP config:" + the fastmcp install command

   Claude Code manages MCP server lifecycle via stdio — it spawns mcp_server.py
   on demand when a session starts. The startup script does NOT launch the MCP server.
```

**Key point on MCP server lifecycle (HIGH confidence, from FastMCP docs):** With stdio transport, Claude Code spawns the server subprocess per session. The startup script only needs to ensure the DB container is healthy. The MCP server process itself is managed by the Claude Code client, not by a startup script.

---

## Config Management

All runtime config through environment variables. No config files with secrets.

| Variable | Used By | Example |
|---|---|---|
| `OPENAI_API_KEY` | Embedder, MCP server (query embed) | `sk-...` |
| `PGVECTOR_DSN` | Ingestion script, MCP server | `postgresql://postgres:pass@localhost:5432/docs` |
| `EMBEDDING_MODEL` | Embedder, MCP server | `text-embedding-3-small` |
| `EMBEDDING_DIM` | DB schema init | `1536` |
| `DEFAULT_TOP_K` | MCP server | `5` |

Load from environment directly via `os.environ` — no `python-dotenv` indirection needed for a local tool; a `.env` file the developer sources in their shell is sufficient and keeps the code clean.

---

## Build Order

Build in dependency order — each component can be tested in isolation before the next is wired up:

**Step 1: DB schema** (`scripts/init_db.py`)
- Reason: Everything else depends on the schema. Define the schema first and validate it against a running pgvector container before writing any application code.
- Test: `psql` into the container and confirm the table + HNSW index exist.

**Step 2: Scraper** (`scraper.py`)
- Reason: No dependencies on embedder or DB. Can be fully tested by printing URLs and raw HTML counts.
- Test: Crawl docs.anthropic.com, assert ~200+ URLs discovered, spot-check HTML content.

**Step 3: Chunker** (`chunker.py`)
- Reason: Pure function over HTML strings. Build and test against a handful of saved HTML pages before connecting to the scraper.
- Test: Assert a sample docs page produces the expected chunk boundaries and heading paths.

**Step 4: Embedder** (`embedder.py`)
- Reason: Depends only on the OpenAI SDK. Test in isolation with 2–3 chunks before running the full corpus.
- Test: Assert `len(embedding) == 1536`, assert OpenAI API key is present, check batch round-trip.

**Step 5: Ingestion pipeline** (`ingest.py`)
- Reason: Wire scraper → chunker → embedder → DB write in sequence. First full end-to-end test.
- Test: Run against a single docs page, confirm row appears in `doc_chunks` with non-null embedding.

**Step 6: MCP server** (`mcp_server.py`)
- Reason: Build last, after the DB has real data. Can test the query tool independently via `fastmcp dev mcp_server.py` before registering with Claude Code.
- Test: `fastmcp dev` interactive shell, call `query_docs` with a known query, verify chunks return.

**Step 7: Startup script** (`start.sh`)
- Reason: Glues Docker startup + DB init together. Build last when all individual components work.
- Test: Cold start from no running container, verify DB is ready and MCP server can be registered.

---

## Component Dependency Graph

```
doc_chunks schema
     |
     |──────────────────────────────┐
     |                              |
  Ingestion pipeline             MCP server
  (scraper → chunker              (query_docs tool)
   → embedder → DB write)
```

Ingestion and MCP server are independent processes. They share only the PostgreSQL database. There is no message queue, no shared memory, and no in-process coupling.

---

## Scalability Notes

This is a single-developer local tool. The following are documented for awareness, not action:

| Concern | At current scale (~5K chunks) | If it ever matters |
|---|---|---|
| Embedding cost | ~$0.01/crawl at text-embedding-3-small pricing | Use caching / skip unchanged pages |
| Query latency | HNSW cosine search on 5K rows: <5ms | Non-issue at this scale |
| HNSW index rebuild | Automatic on INSERT; fine for batch ingest | Add `maintenance_work_mem` env var if slow |
| Concurrent queries | stdio = one session at a time; no concurrency | Non-issue for personal use |

---

## Sources

- pgvector schema, index types, HNSW parameters: https://github.com/pgvector/pgvector (Context7 `/pgvector/pgvector`, HIGH confidence)
- FastMCP stdio transport, lifespan, tool definition: https://gofastmcp.com (Context7 `/prefecthq/fastmcp`, HIGH confidence)
- FastMCP Claude Code integration: https://gofastmcp.com/integrations/claude-code (WebFetch, MEDIUM confidence)
- MCP transport comparison (stdio vs SSE vs HTTP): https://dev.to/zoricic/understanding-mcp-server-transports-stdio-sse-and-http-streamable-5b1p (WebSearch, MEDIUM confidence)
- pgvector Python psycopg adapter: https://github.com/pgvector/pgvector-python (WebSearch + docs, MEDIUM confidence)
- RAG pipeline component breakdown: https://dev.to/derrickryangiggs/rag-pipeline-deep-dive-ingestion-chunking-embedding-and-vector-search-2877 (WebFetch, MEDIUM confidence)
- Docker postgres health check (`pg_isready`): https://github.com/peter-evans/docker-compose-healthcheck (WebSearch, MEDIUM confidence)
