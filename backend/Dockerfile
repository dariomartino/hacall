ARG BUILD_FROM=python:3.12-slim-bookworm
FROM ghcr.io/astral-sh/uv:0.13.4 AS uv

FROM ${BUILD_FROM}
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PROJECT_ENVIRONMENT=/app/.venv UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY hacall ./hacall
COPY run.sh /run.sh
RUN chmod +x /run.sh
EXPOSE 8000
CMD ["/run.sh"]
