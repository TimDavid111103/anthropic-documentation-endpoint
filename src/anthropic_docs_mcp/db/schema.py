import os

import psycopg


def setup_schema(conninfo: str) -> None:
    """
    Create the pgvector extension, doc_chunks table, and HNSW index.

    Fully idempotent: safe to run multiple times. Uses IF NOT EXISTS guards
    so re-running does not error or drop data.

    Args:
        conninfo: PostgreSQL connection string (e.g. DATABASE_URL).
    """
    with psycopg.connect(conninfo) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS doc_chunks (
                id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                url          TEXT NOT NULL,
                heading_path TEXT NOT NULL,
                page_title   TEXT NOT NULL,
                content      TEXT NOT NULL,
                section_depth INTEGER NOT NULL,
                chunk_index  INTEGER NOT NULL,
                start_char   INTEGER NOT NULL,
                end_char     INTEGER NOT NULL,
                embedding    vector(1536) NOT NULL,
                crawled_at   TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_doc_chunks_embedding
            ON doc_chunks
            USING hnsw (embedding vector_cosine_ops)
        """)

        conn.commit()

    print("Schema ready: doc_chunks table and HNSW index initialized")


def main() -> None:
    """
    Entry point for the setup-db CLI command.

    Reads DATABASE_URL from environment and runs the schema migration.
    Raises KeyError if DATABASE_URL is not set.
    """
    database_url = os.environ["DATABASE_URL"]
    setup_schema(conninfo=database_url)
