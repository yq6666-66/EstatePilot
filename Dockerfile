FROM node:24-alpine AS frontend
WORKDIR /srv
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY web/ .
RUN npm run build

FROM python:3.13-slim AS deps
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /srv
RUN python -m pip install --no-cache-dir uv==0.11.23
COPY api/pyproject.toml api/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

FROM python:3.13-slim
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 APP_ENV=saas AI_MODE=replay EP_PUBLIC=1 EP_WEB_DIR=/srv/web PORT=8080
WORKDIR /srv
COPY --from=deps /opt/venv /opt/venv
COPY api/app app
COPY api/migrations migrations
COPY api/alembic.ini .
COPY --from=frontend /srv/dist web
USER 10001
CMD ["sh","-c","exec uvicorn app.main:app --host 0.0.0.0 --port \"$PORT\" --no-access-log"]
