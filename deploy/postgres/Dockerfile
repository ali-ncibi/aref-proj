# Postgres 17 with pgvector 1.0.0 and pg_textsearch 1.5.1 (BM25).
#
# The stock ParadeDB image ships pgvector 0.8.7, but this database was created
# with pgvector 1.0.0. Adding BM25 to the pgvector image keeps the vector
# extension at the version that built the existing HNSW indexes.
#
# pg_textsearch is under the PostgreSQL License. pg_search (AGPL-3.0) was
# removed in migration 0017.
FROM pgvector/pgvector:1.0.0-pg17

ARG PG_TEXTSEARCH_VERSION=1.5.1
ARG TARGETARCH

USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl unzip \
    && curl -fsSL -o /tmp/pgts.zip \
        "https://github.com/timescale/pg_textsearch/releases/download/v${PG_TEXTSEARCH_VERSION}/pg-textsearch-v${PG_TEXTSEARCH_VERSION}-pg17-${TARGETARCH}.zip" \
    && unzip -q -o /tmp/pgts.zip -d /tmp/pgts \
    && apt-get install -y --no-install-recommends /tmp/pgts/*.deb \
    && rm -rf /tmp/pgts /tmp/pgts.zip /var/lib/apt/lists/*

# pg_textsearch must be loaded at server start.
CMD ["postgres", "-c", "shared_preload_libraries=pg_textsearch"]
