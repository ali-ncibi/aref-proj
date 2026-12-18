FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev

COPY backend/ ./

FROM base AS api

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM base AS worker

ENV UV_TORCH_BACKEND=cpu
RUN uv sync --frozen --no-dev --extra worker

RUN docling-tools models download || (sleep 5 && docling-tools models download)
ENV DOCLING_ARTIFACTS_PATH=/root/.cache/docling/models \
    HF_HUB_OFFLINE=1

CMD ["arq", "app.workers.main.WorkerSettings"]
