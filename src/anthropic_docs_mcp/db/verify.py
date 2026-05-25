import os
import sys

import numpy
import psycopg
from pgvector.psycopg import register_vector


def verify_db(conninfo: str) -> None:
    """
    Smoke test the full pgvector stack end-to-end.

    Inserts a synthetic 1536-dimensional embedding into doc_chunks, queries
    by cosine similarity, asserts the inserted row is returned as the top
    result with similarity > 0.99, then deletes the test row. No test data
    remains after this function returns.

    Args:
        conninfo: PostgreSQL connection string (e.g. DATABASE_URL).

    Raises:
        AssertionError: If the cosine similarity check fails.
        psycopg.Error: If any database operation fails.
    """
    with psycopg.connect(conninfo) as conn:
        register_vector(conn)

        rng = numpy.random.default_rng(42)
        raw_vector = rng.random(1536).astype(numpy.float32)
        norm = numpy.linalg.norm(raw_vector)
        embedding = raw_vector / norm

        row = conn.execute(
            """
            INSERT INTO doc_chunks (
                url, heading_path, page_title, content,
                section_depth, chunk_index, start_char, end_char, embedding
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s
            ) RETURNING id
            """,
            (
                "https://test.example.com",
                "Test > Verify",
                "Smoke Test",
                "This is a verification row",
                1,
                0,
                0,
                28,
                embedding,
            ),
        ).fetchone()

        if row is None:
            raise AssertionError("INSERT RETURNING returned no row")

        inserted_id = row[0]

        result = conn.execute(
            """
            SELECT id, url, heading_path, 1 - (embedding <=> %s) AS similarity
            FROM doc_chunks
            ORDER BY embedding <=> %s
            LIMIT 1
            """,
            (embedding, embedding),
        ).fetchone()

        if result is None:
            raise AssertionError("Cosine similarity query returned no rows")

        returned_id, _url, _heading_path, similarity = result

        if returned_id != inserted_id:
            raise AssertionError(
                f"Top result id {returned_id} does not match inserted id {inserted_id}"
            )

        if similarity <= 0.99:
            raise AssertionError(
                f"Similarity {similarity:.6f} is not > 0.99 — expected ~1.0 for same vector"
            )

        conn.execute("DELETE FROM doc_chunks WHERE id = %s", (inserted_id,))
        conn.commit()

    print("verify-db PASSED: insert, cosine query, and cleanup all succeeded")


def main() -> None:
    """
    Entry point for the verify-db CLI command.

    Reads DATABASE_URL from environment, runs the smoke test, and exits
    with code 0 on success or 1 on any failure.
    """
    database_url = os.environ["DATABASE_URL"]
    try:
        verify_db(conninfo=database_url)
    except Exception as exc:
        print(f"verify-db FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
    sys.exit(0)
