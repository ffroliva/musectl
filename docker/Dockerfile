# musectl in a container. docker/README.md states what is and is not verified.
FROM ghcr.io/astral-sh/uv:0.8.16@sha256:f228383e3aca00ab1a54feaaceb8ea1ba646b96d3ee92dc20f5e8e3dcb159c9f AS uv
FROM python:3.12-slim-trixie@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14

COPY --from=uv /uv /usr/local/bin/uv

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_CACHE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright \
    PATH=/opt/venv/bin:$PATH

WORKDIR /opt/musectl

# Locked dependencies and the browser come first, so a source change reuses these layers.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
# The full Chromium: the window of `auth login` cannot use the headless shell.
# ffmpeg is for the recipes; musectl itself does not call it.
# libatomic1 first: Playwright's Node needs it before it can install anything else.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 ffmpeg \
    && playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

# Named one by one: nothing else in the build context can reach a layer.
COPY hatch_build.py README.md LICENSE THIRD_PARTY_NOTICES.md ./
COPY docs ./docs
COPY src ./src
# Not editable: an editable install skips the build hook that ships the documentation.
RUN uv sync --frozen --no-dev --no-editable

# The MCP server offers no tool that spends quota unless the run turns it on.
ENV MUSECTL_HOME=/data \
    MUSECTL_MCP_SPEND=false

RUN useradd --uid 1000 --create-home --home-dir /app musectl \
    && install -d -o musectl -g musectl -m 0700 /data \
    && install -d -o musectl -g musectl /output
VOLUME ["/data"]

USER musectl
WORKDIR /output
CMD ["musectl", "--help"]
