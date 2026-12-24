FROM python:3.13-slim AS deps
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /srv
RUN python -m pip install --no-cache-dir uv==0.11.23
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

FROM python:3.13-slim
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY --from=deps /opt/venv /opt/venv
COPY app app
COPY migrations migrations
COPY alembic.ini .
USER 10001
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000"]
