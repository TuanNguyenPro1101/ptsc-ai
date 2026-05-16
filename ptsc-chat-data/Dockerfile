FROM python:3.11-slim AS builder
WORKDIR /build
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.11-slim
RUN groupadd -r appuser && useradd -r -g appuser appuser
WORKDIR /app/backend
COPY --from=builder /install /usr/local
COPY backend/ .
RUN mkdir -p /app/.cache \
        /app/tenant_overrides \
        /app/tenant_datasets \
        /app/backend/tenant_overrides \
        /app/backend/tenant_datasets \
    && chown -R appuser:appuser /app
USER appuser
EXPOSE 8010
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8010}"]
