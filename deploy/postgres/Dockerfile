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

CMD ["postgres", "-c", "shared_preload_libraries=pg_textsearch"]
