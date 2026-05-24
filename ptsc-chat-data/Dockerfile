FROM python:3.11-slim AS builder
WORKDIR /build
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.11-slim
RUN groupadd -r appuser && useradd -r -g appuser appuser
WORKDIR /app/backend
COPY --from=builder /install /usr/local
COPY backend/ .
# Industry templates (schema.sql, metrics.yml, ...) are read at runtime by the
# tenant provisioner and template catalog via parents[1]/templates -> /app/templates.
# Without this the Postgres per-tenant provisioning for activated orgs fails with
# "Unknown industry template ...: /app/templates/<industry>/schema.sql not found".
COPY templates/ /app/templates/
COPY skills/ /app/skills/
RUN mkdir -p /app/.cache \
        /app/tenant_overrides \
        /app/tenant_datasets \
        /app/backend/tenant_overrides \
        /app/backend/tenant_datasets \
    && chown -R appuser:appuser /app
USER appuser
EXPOSE 8010
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8010}"]
