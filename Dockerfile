FROM ghcr.io/astral-sh/uv:0.12.3 AS uv

FROM python:3.12-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --locked --no-dev --no-install-project
COPY src/ src/
ARG CHROMA_INSTALL_SCANNER=0
ARG CHROMA_INSTALL_RFID=0
ARG CHROMA_INSTALL_NIX=0
RUN set --; \
    if [ "$CHROMA_INSTALL_SCANNER" = "1" ]; then set -- "$@" --extra scanner; fi; \
    if [ "$CHROMA_INSTALL_RFID" = "1" ]; then set -- "$@" --extra rfid; fi; \
    if [ "$CHROMA_INSTALL_NIX" = "1" ]; then set -- "$@" --extra nix; fi; \
    uv sync --locked --no-dev --no-editable "$@"

FROM python:3.12-slim-bookworm
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    CHROMA_DB=/data/colors.sqlite3 \
    CHROMA_BAMBU_PROFILES=/profiles/BBL
RUN groupadd --gid 10001 chroma \
    && useradd --uid 10001 --gid 10001 --no-create-home chroma \
    && install -d -o chroma -g chroma /data \
    && mkdir -p /profiles/BBL
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
USER chroma
EXPOSE 8000
CMD ["spoolsense-chroma", "--host", "0.0.0.0", "--port", "8000"]
