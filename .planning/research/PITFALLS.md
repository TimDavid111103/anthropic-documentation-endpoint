# Domain Pitfalls

**Domain:** Local RAG pipeline + MCP server for Anthropic documentation
**Target site:** docs.anthropic.com
**Stack:** Python, crawl4ai/httpx, OpenAI embeddings, pgvector, fastmcp
**Researched:** 2026-05-24

---

## Critical Pitfalls

Mistakes that cause silent failures, rewrites, or broken retrieval with no error message.

---

### Pitfall 1: Stdout Pollution Breaks the MCP stdio Protocol

**What goes wrong:** Any `print()`, startup banner, library debug log, or uncaught exception traceback written to stdout corrupts the JSON-RPC stream that Claude Code reads. The client drops the connection and logs a generic parse error with no indication of what printed. The server works fine in a terminal but fails completely inside Claude Code.

**Why it happens:** The MCP stdio transport uses stdout as its exclusive protocol channel. Every byte on stdout must be valid JSON-RPC. Python libraries (httpx, psycopg, dotenv) often print to stdout on import or startup unless explicitly configured otherwise.

**Consequences:** Claude Code shows a connection error. No tool calls reach the server. The root cause is invisible because the symptom ("invalid JSON") never names which library was the culprit.

**Warning signs:**
- MCP server works when you run it manually but fails when Claude Code launches it
- Claude Code logs `-32000: Connection closed` or a JSON parse error immediately on startup
- Adding any import causes the server to stop responding

**Prevention:**
- Set all logging to stderr from day one: use `logging.basicConfig(stream=sys.stderr)` or fastmcp's `get_logger()` which routes to stderr
- Never use bare `print()` in server code; use `print(..., file=sys.stderr)` for debug output
- Audit third-party library startup output — suppress it at import time or redirect stderr-only
- Test the server with a raw JSON-RPC client before connecting Claude Code

**Phase:** MCP server implementation phase. Address before any other tool logic.

---

### Pitfall 2: IVFFlat Index Built on Empty or Partially Loaded Table

**What goes wrong:** IVFFlat partitions the vector space into clusters at index-creation time using k-means. If the index is created before all embeddings are loaded, the centroids are computed on a tiny, unrepresentative sample. Queries return wrong results — poor recall — with no error message. PostgreSQL does not warn you.

**Why it happens:** A natural sequence is "create table → create index → insert data." With IVFFlat this is backwards — inserting after index creation produces meaningless cluster assignments.

**Consequences:** Silent recall degradation. Nearest-neighbor queries return plausible-looking but wrong results. The system appears to work during testing with a small corpus, then fails as more embeddings are added.

**Warning signs:**
- Query results change dramatically when you insert more data
- `EXPLAIN` shows the index is used but results feel off
- Re-creating the index on the full table suddenly returns better results

**Prevention:**
- Use HNSW instead of IVFFlat for this project (HNSW builds incrementally and handles the insert-then-query pattern correctly)
- If IVFFlat is chosen: load all data first, create index last, never add data after without rebuilding
- Schema setup script should create the index as the final step of the seeding process, not the table creation step

**Phase:** Database setup and seeding phase.

---

### Pitfall 3: Distance Metric Mismatch Between Index and Query

**What goes wrong:** pgvector supports three distance operators: `<->` (L2/Euclidean), `<=>` (cosine), `<#>` (negative inner product). If the index is created with one operator and queries use a different one, PostgreSQL silently falls back to a full table scan. No error is raised. Performance degrades at scale; correctness degrades if the semantics of the two metrics differ for your embedding space.

**Why it happens:** OpenAI's `text-embedding-3-small` outputs unit-normalized vectors, making cosine distance and inner product equivalent and both more meaningful than L2. Developers often create an L2 index from copy-pasted examples without checking what their embedding model produces.

**Consequences:** Full table scan on every query (slow at 500+ rows). Potentially lower-quality results if the semantic ordering of L2 differs from cosine for your data.

**Warning signs:**
- `EXPLAIN ANALYZE` shows `Seq Scan` instead of `Index Scan` on the embeddings table
- Query latency doesn't improve after creating an index

**Prevention:**
- For OpenAI embeddings: use cosine distance (`<=>`) for both index creation and queries
- Create the index with: `CREATE INDEX ON chunks USING hnsw (embedding vector_cosine_ops)`
- Query with: `ORDER BY embedding <=> $1 LIMIT 5`
- Run `EXPLAIN` on the first query and verify index usage before shipping

**Phase:** Database setup phase. Verify with `EXPLAIN` immediately after first query implementation.

---

### Pitfall 4: MCP Tool Response Fills the Context Window

**What goes wrong:** A `query_docs` tool that returns 10 chunks of 800 tokens each returns ~8,000 tokens per call. In a Claude Code session that makes several tool calls and accumulates context, this exhausts the working context window, triggering auto-compaction which destroys the model's working memory mid-task.

**Why it happens:** RAG pipelines are designed to retrieve relevant context, but returning too many chunks or chunks that are too long turns the solution into the problem. The MCP spec has no enforced response size limit — the server can return anything.

**Consequences:** Context rot: the model re-reads files to recover lost context, consuming more tokens, triggering more compaction. Task completion fails in long sessions.

**Warning signs:**
- Claude Code performs well on single-question sessions but degrades on multi-step tasks
- You observe compaction messages during sessions that started with a `query_docs` call

**Prevention:**
- Cap `top_k` at 5 chunks maximum; 3 is often sufficient for a focused query
- Cap individual chunk size at 400-600 tokens during chunking (enforced at embed time)
- Return only the fields the caller needs: `content`, `source_url`, `heading_path` — omit internal IDs and metadata
- Consider truncating chunk content to 500 characters as a tool-response-level safeguard if chunks vary in size

**Phase:** MCP tool design phase and chunking phase (both must agree on chunk size limits).

---

### Pitfall 5: Full Re-Embed on Every Re-Crawl

**What goes wrong:** A naive re-crawl pipeline truncates the `chunks` table and re-embeds every page from scratch. For docs.anthropic.com (~hundreds of pages), this costs real OpenAI API money, takes significant time, and is entirely avoidable since most pages didn't change.

**Why it happens:** Simplest implementation is `DELETE FROM chunks; re-crawl everything; INSERT`. Incremental tracking requires extra state.

**Consequences:** Unnecessary embedding API cost on every refresh. Long re-crawl times make manual refreshes painful enough that you stop doing them.

**Warning signs:**
- Re-crawl always takes the same amount of time regardless of how much the site changed
- OpenAI usage dashboard shows embedding calls proportional to total doc count, not changed doc count

**Prevention:**
- Store a `content_hash` (SHA-256 of the raw page HTML or cleaned text) per URL in the database at ingest time
- On re-crawl: fetch the page, compute hash, compare to stored hash — only re-embed if different
- Maintain a `last_crawled_at` and `embedding_model` column so you can selectively invalidate when you change models or chunking logic
- Do NOT mix embeddings from different model versions in the same table — if you change from `text-embedding-3-small` to another model, truncate and re-embed everything

**Phase:** Scraper and database schema phase. Content hash column must be in the schema from day one.

---

## Moderate Pitfalls

---

### Pitfall 6: Docker Startup Race Condition

**What goes wrong:** The startup script launches the Docker container, then immediately tries to run the Python MCP server (which connects to PostgreSQL). PostgreSQL is not ready to accept connections for several seconds after the container starts. The Python process fails with a connection refused error.

**Why it happens:** Docker marks a container as "running" the moment the process starts, not when the service inside is ready. A simple `docker start && python mcp_server.py` sequence has an unavoidable window where the DB is still initializing.

**Consequences:** The startup script fails intermittently or consistently depending on machine speed. Users re-run the script manually without understanding why it failed.

**Warning signs:**
- Script succeeds on second run but not first
- Error is `psycopg.OperationalError: connection refused` immediately after docker start

**Prevention:**
- Use `pg_isready` in a poll loop in the startup script:
  ```bash
  until docker exec <container> pg_isready -U postgres; do sleep 1; done
  ```
- Alternatively, add application-level retry logic in the Python DB connection code with 5 retries and 1-second backoff
- The startup script should own this responsibility; do not rely on the MCP server to retry on first connect

**Phase:** Startup script phase.

---

### Pitfall 7: URL Normalization Creates Duplicate Crawl Entries

**What goes wrong:** The same page is crawled multiple times under different URL representations: with/without trailing slash, with URL fragment (`#section-title`), with redundant query parameters, or with `http://` vs `https://`. Each variant is stored as a separate chunk set, creating duplicate embeddings that consume storage and degrade retrieval (the same content ranks twice).

**Why it happens:** Crawlers follow links as-found. Documentation sites (including docs.anthropic.com) frequently use anchor links (`#`) for in-page navigation sections. Crawl4AI's deep crawler visited-URL set uses exact string matching, so `https://docs.anthropic.com/page` and `https://docs.anthropic.com/page#section` are treated as different pages.

**Consequences:** Duplicate chunks in the vector store. A query hits the same content multiple times in top-k results. Storage bloat.

**Warning signs:**
- The chunk count is much higher than the number of expected pages
- Multiple chunks have the same source URL except for `#fragment` suffixes

**Prevention:**
- Normalize URLs before adding to the visited set: strip fragments (`#...`), strip trailing slashes, enforce `https://`
- Use `include_external=False` in crawl4ai's deep crawl config to prevent crawling to external domains (GitHub links in the Anthropic docs, etc.)
- Set a domain scope filter to `docs.anthropic.com` only
- Log the unique normalized URL count before embedding to catch this early

**Phase:** Scraper implementation phase.

---

### Pitfall 8: Heading-Based Chunks Lose Parent Context

**What goes wrong:** A chunk generated under an `h3` heading carries only that heading's text, not the path of parent headings above it. When the `h3` says "Authentication" but its parent `h2` is "API Reference > Messages", the chunk looks like it's about generic authentication rather than the Messages API. Retrieval works poorly for narrow queries.

**Why it happens:** A simple "split on heading" implementation uses the immediately-preceding heading as the chunk title. The heading hierarchy above is not included.

**Consequences:** Chunks that are semantically ambiguous without their parent context. Queries for "messages authentication" or "tool use streaming" fail to retrieve the right chunk because the `h3` text alone doesn't capture the full topic.

**Warning signs:**
- Short `h3`-level headings like "Parameters", "Response", "Errors" appear as chunk titles without disambiguation
- Retrieval tests show correct pages not surfacing for specific queries

**Prevention:**
- Store and include the full heading path in each chunk: `"Claude Code > Configuration > Environment Variables > ANTHROPIC_API_KEY"`
- Include the heading path as a prefix in the text that gets embedded, not just as metadata
- The chunk's embeddable text should be: `[h1 > h2 > h3]\n\n[chunk content]`

**Phase:** Chunking implementation phase.

---

### Pitfall 9: Token Limit Exceeded on Long Pages

**What goes wrong:** A single heading section in the Anthropic docs (e.g., a large API reference section or a long model overview) produces a chunk that exceeds `text-embedding-3-small`'s 8,191-token limit. The OpenAI API returns a `400` error and the entire crawl batch fails.

**Why it happens:** Heading-based chunking produces variable-length chunks. A section under a single `h2` with no sub-headings can be arbitrarily long.

**Consequences:** Embedding batch fails mid-crawl. Without explicit error handling, the entire run may abort, losing progress.

**Warning signs:**
- `openai.BadRequestError` with "maximum context length" in the message
- Specific pages (usually API reference pages) always fail

**Prevention:**
- After heading-based splitting, add a secondary max-token guard: if a chunk exceeds 500 tokens (conservative; well under 8,191), split it at the nearest paragraph boundary
- Count tokens using `tiktoken` before submitting to the embedding API
- Never use raw character counts — token counts can differ significantly for code-heavy documentation

**Phase:** Chunking implementation phase.

---

### Pitfall 10: Embedding Drift When Re-Crawling After Model Change

**What goes wrong:** You re-crawl a subset of pages and embed them. If the embedding model, normalization, or chunking logic changed since the original crawl, the new vectors live in a different geometric space than the old ones. The vector store now contains mixed-provenance embeddings. Cosine similarity between a new query vector and an old document vector is meaningless.

**Why it happens:** Partial re-crawl updates some rows while leaving others unchanged. Any change to the embedding model version, API parameters, or chunk preprocessing silently makes old and new vectors incompatible.

**Consequences:** Retrieval quality degrades silently. Some queries return good results (new vectors), others return garbage (old vectors compared against new query vector). No error is ever raised.

**Warning signs:**
- After a partial re-crawl, some pages stop appearing in results that previously returned them
- Query results are inconsistent between runs on the same question

**Prevention:**
- Store `embedding_model` and `chunk_config_hash` per row in the database
- If either changes, treat it as a full invalidation: truncate the table and re-embed everything
- For this project (personal, low volume), a full re-embed is acceptable — make it the documented procedure when changing model or chunking config

**Phase:** Database schema phase (add metadata columns) and re-crawl CLI design phase.

---

### Pitfall 11: Async Pool Created Before Event Loop Starts (psycopg3)

**What goes wrong:** psycopg3's `AsyncConnectionPool` has a known issue where creating the pool before the asyncio event loop is running leads to connection leaks and pool exhaustion. The pool appears initialized but silently fails under load.

**Why it happens:** Module-level pool instantiation (common in scripts) runs before `asyncio.run()`. The pool's internal background tasks are attached to the wrong event loop.

**Consequences:** Intermittent connection failures under concurrent embedding inserts. Pool appears healthy but connections are never returned.

**Warning signs:**
- Works with a single insert, fails with concurrent inserts
- psycopg3 logs `PoolTimeout` warnings after the first few successful operations

**Prevention:**
- Always create `AsyncConnectionPool` inside an async context (inside `asyncio.run()` or a lifespan function)
- Use it as an async context manager: `async with AsyncConnectionPool(...) as pool:`
- For this project's mostly-synchronous scrape-and-embed workflow, use synchronous psycopg3 (`psycopg.connect()`) instead of the async pool unless concurrent inserts are needed

**Phase:** Database layer implementation phase.

---

## Minor Pitfalls

---

### Pitfall 12: Import Path Errors in Multi-Component Python Project

**What goes wrong:** The project has multiple components (scraper, embedder, MCP server, startup script). Running individual scripts with `python src/mcp_server.py` fails with `ModuleNotFoundError` because relative imports don't work when running a file directly — they only work when running as a module (`python -m src.mcp_server`).

**Prevention:**
- Install the project as an editable package from the start: `pip install -e .` with a `pyproject.toml` that declares `[project.scripts]`
- Use `[project.scripts]` entrypoints for all invocable components: `crawl = "anthropic_docs.crawl:main"`
- All imports within the package use absolute imports from the package root, never relative imports for cross-component references
- Document the setup step: `pip install -e .` must be run once after cloning

**Phase:** Project scaffolding phase (first thing to establish).

---

### Pitfall 13: HNSW Index Build Fails Due to Insufficient `maintenance_work_mem`

**What goes wrong:** Building an HNSW index on a large embeddings table (500+ rows at 1536 dimensions) requires substantial working memory. If `maintenance_work_mem` is at the PostgreSQL default (64MB), the index build spills to disk and becomes extremely slow or fails.

**Prevention:**
- Before creating the HNSW index, set: `SET maintenance_work_mem = '256MB';`
- For this project's scope (hundreds of pages), this is unlikely to be a problem, but add it as a comment in the schema setup script for future reference

**Phase:** Database setup phase.

---

### Pitfall 14: OpenAI Embedding Batch Size Too Large

**What goes wrong:** Sending too many chunks in a single embedding API call hits undocumented per-request token limits (~300K tokens total per batch). The API returns a `400` error without clearly stating the batch was too large. This is distinct from the per-chunk 8,191-token limit.

**Prevention:**
- Batch at most 100 chunks per API call, regardless of individual chunk sizes
- Use `tiktoken` to track running token count per batch; flush the batch when it would exceed 250K tokens
- Implement exponential backoff on `RateLimitError` responses

**Phase:** Embedding implementation phase.

---

### Pitfall 15: docs.anthropic.com Uses Client-Side Rendering

**What goes wrong:** docs.anthropic.com is a JavaScript-rendered SPA. An httpx-based scraper that fetches raw HTML gets the skeleton shell with minimal content — none of the actual documentation text is present in the initial HTML response.

**Why it happens:** Modern documentation sites (Mintlify, Docusaurus, etc.) hydrate content client-side. The HTML served to raw HTTP clients contains only bootstrap JS, not the rendered text.

**Consequences:** Crawling with plain httpx produces nearly-empty chunks. Embeddings are created for navigation chrome rather than documentation content.

**Warning signs:**
- Raw `httpx.get()` response for a docs page contains almost no visible text
- Chunk content is just nav items and "Loading..." placeholders

**Prevention:**
- Use crawl4ai (which uses Playwright under the hood) rather than plain httpx for this specific site
- Verify content extraction by printing the first 500 characters of the first crawled page before proceeding to embedding
- If using httpx as a fallback: check if the site has a static build at `llms.txt` or a sitemap that provides content differently

**Phase:** Scraper implementation phase. Verify extraction quality on the very first page before building out the full pipeline.

---

## Phase-Specific Warnings

| Phase | Likely Pitfall | Mitigation |
|-------|---------------|------------|
| Project scaffolding | Relative import failures across scraper/server/CLI modules | Install as editable package (`pip install -e .`) before writing any cross-module imports |
| Database schema design | Missing `content_hash`, `embedding_model`, `chunk_config_hash` columns | Add these columns to the schema even if unused initially; they're cheap and prevent a schema migration later |
| Scraper implementation | docs.anthropic.com JS rendering, URL fragment duplicates, external domain crawl escape | Use crawl4ai; normalize URLs before dedup check; set `include_external=False`; verify first-page content manually |
| Chunking implementation | Orphaned h3 chunks with no parent context; oversized sections exceeding 8,191 tokens | Store full heading path as chunk prefix; add token-count guard after heading split |
| Embedding implementation | Batch token overflow; missing retry on rate limit; full re-embed on minor change | Batch by token count, not chunk count; store content hash; only re-embed changed pages |
| Database index creation | IVFFlat on partial data; wrong distance operator; index not verified with EXPLAIN | Use HNSW; use `vector_cosine_ops`; run `EXPLAIN` on first query before shipping |
| MCP server implementation | stdout pollution breaking JSON-RPC; large response exhausting context | Route all logs to stderr from the very first line of server code; cap top_k at 5 |
| Startup script | Docker not ready when Python connects | Poll `pg_isready` before launching the MCP server |
| Re-crawl CLI | Full re-embed on unchanged pages; embedding drift from mixed model versions | Content hash comparison before re-embedding; document full-rebuild procedure for model changes |

---

## Sources

- MCP stdio stdout pollution: https://community.postman.com/t/mcp-server-stdout-pollution-causing-invalid-json-rpc-messages-in-claude-desktop/89753
- FastMCP 7 mistakes: https://bigdataboutique.com/blog/building-mcp-servers-with-fastmcp-7-mistakes-to-avoid
- MCP stdio protocol detail: https://medium.com/@laurentkubaski/understanding-mcp-stdio-transport-protocol-ae3d5daf64db
- pgvector IVFFlat vs HNSW: https://medium.com/@philmcc/pgvector-index-selection-ivfflat-vs-hnsw-for-postgresql-vector-search-6eff26aaa90c
- pgvector indexing guide: https://aiven.io/developer/postgresql-pgvector-indexes
- RAG chunking blind spot: https://ragaboutit.com/the-chunking-blind-spot-why-your-rag-accuracy-collapses-when-context-boundaries-matter-most/
- RAG chunking strategies: https://optyxstack.com/rag-reliability/rag-chunking-strategy-chunk-size-overlap-document-structure-recall
- MCP tool response size: https://www.morphllm.com/mcp-output-too-large
- Embedding drift: https://dev.to/dowhatmatters/embedding-drift-the-quiet-killer-of-retrieval-quality-in-rag-systems-4l5m
- Incremental RAG update: https://particula.tech/blog/update-rag-knowledge-without-rebuilding
- Docker health checks: https://docs.docker.com/compose/how-tos/startup-order/
- OpenAI batch token limits: https://community.openai.com/t/max-total-embeddings-tokens-per-request/1254699
- crawl4ai deep crawling: https://docs.crawl4ai.com/core/deep-crawling/
- psycopg3 async pool: https://www.psycopg.org/psycopg3/docs/advanced/pool.html
- Python entrypoints: https://blog.claude.nl/posts/how-to-structure-a-python-project-with-multiple-entry-points/
