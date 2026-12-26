FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM python:3.15-slim AS build
WORKDIR /app
COPY --from=uv /uv /bin/
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_CACHE=1
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev

FROM python:3.15-slim
WORKDIR /app
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
RUN useradd app
COPY --from=build /app/.venv .venv
COPY migrations migrations
COPY app app
USER app
EXPOSE 8000
HEALTHCHECK --start-period=60s --start-interval=2s CMD ["python", "-c", \
    "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0"]
