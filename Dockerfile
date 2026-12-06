FROM node:24-bookworm-slim AS frontend

WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim-bookworm

LABEL org.opencontainers.image.source="https://github.com/soul999cpu/codeatlas"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CODEATLAS_MODEL_CACHE=/opt/codeatlas-model \
    HF_HUB_DISABLE_XET=1
WORKDIR /srv/codeatlas
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 10001 codeatlas \
    && install -d -o codeatlas -g codeatlas "$CODEATLAS_MODEL_CACHE"
COPY backend/app/ backend/app/
COPY --from=frontend /build/dist/ frontend/dist/

USER codeatlas
RUN python -c "from backend.app.services.code_index import Embedder; assert len(Embedder().query('code search')) == 384"
ENV HF_HUB_OFFLINE=1

EXPOSE 8000
CMD ["python", "-m", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
