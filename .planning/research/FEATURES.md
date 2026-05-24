# Feature Landscape

**Domain:** Local RAG pipeline + MCP server for documentation search
**Researched:** 2026-05-24

---

## Table Stakes

Features the tool must have or it is useless as a Claude Code session aid.

| Feature | Why Expected | Complexity | Notes |
|---------|--------------|------------|-------|
| Natural language `query_docs` tool via MCP | Core value prop — Claude Code calls this to retrieve context | Low | One tool, string input, list output |
| Source URL per chunk in results | Without URLs, Claude cannot cite or link; user cannot verify | Low | Stored at ingest time, passed through in query results |
| Section/heading path per chunk | Without heading context, chunks look like floating text; essential for navigation | Low | Extracted at parse time from h1/h2/h3 hierarchy |
| Top-k result count (default 5, caller-adjustable) | Too few misses relevant chunks; too many floods context window | Low | Expose as optional `top_k` parameter with a sane default |
| Chunk text in query result | The actual content is what Claude uses; returning only metadata is useless | Low | Truncate to ~1500 chars to protect context window |
| Single startup command (`./start.sh` or `make start`) | If startup is more than one step the tool will not be used reliably | Low-Med | Docker readiness wait + MCP server launch |
| CLI re-crawl command (`python crawl.py` or similar) | Manual refresh on demand is the agreed contract; must be runnable standalone | Low | Full crawl, drops + rebuilds the vector store |
| pgvector readiness guard before first query | If the DB is not up when MCP receives a query, it should fail loudly, not silently corrupt | Low | Check connection at server startup, raise on failure |
| stdio transport for MCP server | Claude Code (CLI) uses stdio as the default local transport; HTTP adds complexity with no benefit here | Low | fastmcp defaults to stdio; no extra config needed |

---

## Differentiators

Features that improve result quality or developer experience beyond the baseline.

| Feature | Value Proposition | Complexity | Notes |
|---------|-------------------|------------|-------|
| Heading path as structured field (`h1 > h2 > h3`) | Enables filtering and display; tells Claude where in the docs a chunk lives | Low | Parse at scrape time; store as text string and/or array |
| Char offset metadata (start_char, end_char within page) | Enables future deduplication and incremental diffing; useful for debugging | Low | Captured naturally during chunking; near-free to store |
| `page_title` as a separate column | Distinct from heading path; allows grouping results from the same page | Low | Single extra field in the DB schema |
| `section_depth` integer (0=h1, 1=h2, 2=h3) | Lets callers prefer top-level conceptual chunks over deep sub-sections for high-level queries | Low | Derived from heading tag at parse time |
| `total_chunks` + `crawled_at` in crawl summary | Gives immediate feedback on crawl completion; useful for confirming freshness | Low | Print to stdout at end of crawl, optionally persist to a metadata table |
| Verbose progress during crawl (page count, embeddings batched) | Long crawls (200+ pages) feel stuck without feedback; confidence that something is happening | Low | `tqdm` or manual `print` every N pages |
| `query_docs` returns `score` per chunk | Allows Claude to discard low-confidence chunks; surfaces retrieval quality | Low | pgvector cosine distance is already computed; expose it |
| Graceful "no results" response | If nothing exceeds a threshold, return empty list with a message rather than low-relevance noise | Low | Score threshold configurable at query time |
| Hybrid search: BM25 + vector fusion | Exact technical term matching (API names, error codes) that pure vector search misses | High | Requires `pg_bm25`/`pgsearch` extension or separate FTS index; adds alpha-tuning; +12% recall at cost of infra complexity — defer to v2 |
| Cross-encoder re-ranking | Improves precision on top-N results; best for UI-facing tools where ranking order matters | High | +~11% precision; adds 80-120ms latency per query; cross-encoder model dependency; not justified for LLM context injection — defer to v2 |
| Incremental re-crawl (hash-based diff) | Skips unchanged pages; much faster on small doc updates | Med | Requires storing page hashes; detecting new/deleted pages adds edge cases; not needed for infrequent manual refresh — defer to v2 |
| Metadata filtering in query (e.g., `section="API Reference"`) | Narrows retrieval to a doc section; useful if Anthropic docs grow large | Med | Requires pgvector WHERE clause support; adds filter parameter to MCP tool; worth it only if result quality degrades on section-specific queries |

---

## Anti-Features

Things to deliberately NOT build in v1.

| Anti-Feature | Why Avoid | What to Do Instead |
|--------------|-----------|-------------------|
| Auth / API keys on the MCP server | Local stdio transport uses OS-level process trust; adding auth is pure overhead with zero security benefit in this threat model | Trust the stdio boundary; never expose over network |
| HTTP/SSE transport for the MCP server | Adds network config, port conflicts, firewall concerns; no benefit for single-user local use | Use stdio; reconsider only if remote access ever needed |
| Web UI / dashboard | Personal CLI tool; a UI adds a frontend dependency, serve process, and maintenance surface with no value for a solo developer | Return results as JSON text from MCP tool; Claude renders them |
| Multi-source support (non-Anthropic docs) | Scope creep; source disambiguation adds metadata complexity and risks retrieval noise | Pin to docs.anthropic.com; add sources at a phase boundary after v1 ships |
| Scheduled / automatic re-crawl (cron) | Adds daemon complexity and wasted OpenAI API spend on unchanged content | CLI-triggered manual refresh only |
| Semantic or fixed-size chunking strategy | Heading-based chunking already aligns with docs structure; multiple strategies require benchmarking and add code paths | One chunking strategy per v1; revisit if chunks produce poor results empirically |
| LLM-based answer synthesis in the MCP tool | The MCP tool should return raw chunks; answer synthesis is Claude's job; adding it inside the tool doubles latency, burns tokens, and removes context control from the caller | Return chunk text + metadata; let Claude reason over it |
| Embedding model choice / abstraction layer | text-embedding-3-small is chosen; abstraction for other providers adds indirection with no current user | Hard-code the model; change it as a deliberate decision if needed |
| Result caching / query cache | Personal tool; same query twice is rare; cache invalidation on re-crawl adds complexity | Re-query pgvector on every call; latency is acceptable at personal scale |
| Admin tools / seed data UI | One-off setup steps belong in the CLI and README, not a separate UI | Document the setup steps; make them runnable with one command |
| God-tool with `action` parameter | `search(action="query",...) / search(action="list_sections",...)` confuses the model about valid parameter combinations | One focused `query_docs` tool; add separate tools only for genuinely distinct operations |

---

## Feature Dependencies

```
pgvector running (Docker) → crawl pipeline can write embeddings
crawl pipeline complete   → query_docs returns useful results
query_docs tool defined   → MCP server is useful to Claude Code
startup script            → Docker + MCP server brought up together
```

One-time order:
```
1. Docker container up
2. Schema migration (CREATE TABLE + CREATE INDEX)
3. Crawl + embed (populates the table)
4. MCP server start (reads from the table)
```

Re-crawl order:
```
1. DROP + recreate table (or TRUNCATE + reindex)
2. Crawl + embed (repopulates)
3. MCP server does not need restart (it re-queries on each call)
```

---

## MCP Tool Interface (Canonical)

### `query_docs` — input schema

```json
{
  "type": "object",
  "properties": {
    "query": {
      "type": "string",
      "description": "Natural language question or search terms. Examples: 'how does tool_use work', 'streaming API response format', 'claude-3-5-sonnet pricing'"
    },
    "top_k": {
      "type": "integer",
      "description": "Number of chunks to return. Defaults to 5.",
      "default": 5,
      "minimum": 1,
      "maximum": 20
    }
  },
  "required": ["query"]
}
```

### `query_docs` — output schema (list of chunks)

Each result object in the returned list:

```json
{
  "type": "object",
  "properties": {
    "chunk_text": {
      "type": "string",
      "description": "The doc content, truncated to ~1500 chars"
    },
    "source_url": {
      "type": "string",
      "description": "Canonical URL of the page this chunk came from"
    },
    "heading_path": {
      "type": "string",
      "description": "Slash-separated heading breadcrumb, e.g. 'Models > Claude 3.5 Sonnet > Context window'"
    },
    "page_title": {
      "type": "string",
      "description": "The page h1 or <title> tag value"
    },
    "score": {
      "type": "number",
      "description": "Cosine similarity score (0–1). Higher is more relevant."
    }
  },
  "required": ["chunk_text", "source_url", "heading_path", "score"]
}
```

FastMCP can generate this automatically from a Python dataclass return type. Use `ToolResult` with `TextContent` for the human-readable summary and `structured_content` for the array — or simply return a list of dicts serialized as text if structured output is not yet supported by the MCP client.

---

## Chunking Metadata That Matters

Fields to store in the `doc_chunks` table, ranked by value:

| Field | Type | Why It Matters | Cost to Store |
|-------|------|---------------|---------------|
| `source_url` | text | Source attribution; required for every result | Near-zero |
| `heading_path` | text | Navigation context; tells Claude where in docs the chunk lives | Near-zero |
| `page_title` | text | Grouping; distinguishes chunks from same page | Near-zero |
| `chunk_text` | text | The content itself | Already needed |
| `section_depth` | smallint | Priority weighting; h1 chunks are higher-level | Near-zero |
| `start_char` | int | Debugging; future incremental diffing | Near-zero |
| `end_char` | int | Debugging; chunk size verification | Near-zero |
| `crawled_at` | timestamptz | Freshness indicator; show when docs were last indexed | Near-zero |
| `embedding` | vector(1536) | The retrieval vector (text-embedding-3-small dimension) | Required |

Fields explicitly NOT needed in v1:

- `chunk_hash` — only needed for incremental re-crawl
- `token_count` — only needed for token-budget enforcement
- `parent_chunk_id` — only needed for hierarchical retrieval

---

## Re-Crawl UX Expectations

### What "good" looks like for a manual CLI command

```
$ python crawl.py

[1/3] Crawling docs.anthropic.com...
  Pages discovered: 0
  Pages fetched: 47 / ~200
  Pages fetched: 134 / ~200
  Pages fetched: 203 (complete)

[2/3] Chunking and embedding...
  Chunks created: 1,847
  Embedding batch 1/37...
  Embedding batch 37/37 (complete)
  OpenAI tokens used: ~2.1M (~$0.21)

[3/3] Writing to pgvector...
  Rows inserted: 1,847
  Index rebuilt.

Done in 4m 32s. MCP server ready.
```

### Concrete UX requirements

- Print page count as it grows — a 200-page crawl takes minutes; silence is alarming
- Print embedding batch progress — OpenAI calls are the slow path; show which batch is in-flight
- Print estimated token cost after embedding — the user pays per token; this is actionable
- Exit with non-zero status on failure — startup script should not launch MCP server if crawl fails
- Full refresh only (v1) — TRUNCATE or DROP+CREATE before writing new rows; no partial state
- Idempotent — running crawl twice produces the same DB state; no duplicate rows
- No restart of MCP server required after re-crawl — server re-queries on each call

---

## MVP Recommendation

Build in this order:

1. **Chunking + embedding pipeline** — crawl → chunk → embed → write to pgvector. This is the hard dependency for everything else.
2. **`query_docs` MCP tool** — pure vector cosine search, top-k, returns chunk text + source URL + heading path + score. This is the core value.
3. **Startup script** — Docker up + schema migration + MCP server launch in one command.
4. **Re-crawl CLI command** — TRUNCATE, re-crawl, re-embed, re-write.

Defer everything in the Differentiators section marked "High" complexity (hybrid search, re-ranking, incremental crawl) until v1 is validated in real Claude Code sessions and retrieval quality is empirically measured as insufficient.

---

## Sources

- FastMCP tool schema documentation: https://gofastmcp.com/servers/tools (via Context7, HIGH confidence)
- Claude Code Agent SDK MCP documentation: https://code.claude.com/docs/en/agent-sdk/mcp (official, HIGH confidence)
- Hybrid search + re-ranking in production RAG: https://towardsdatascience.com/hybrid-search-and-re-ranking-in-production-rag/ (MEDIUM confidence)
- MCP server anti-patterns 2026: https://www.digitalapplied.com/blog/mcp-server-anti-patterns-design-mistakes-2026-developer-guide (MEDIUM confidence)
- RAG chunk metadata alignment: https://dev.to/dowhatmatters/chunk-boundary-and-metadata-alignment-the-hidden-source-of-rag-instability-78b (MEDIUM confidence)
- Metadata-aware chunking: https://unstructured.io/insights/how-to-use-metadata-in-rag-for-better-contextual-results (MEDIUM confidence)
