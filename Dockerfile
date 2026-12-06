FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY world ./world
COPY episodes ./episodes
COPY assets ./assets
RUN uv sync --frozen --no-dev

ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
VOLUME /app/runs

# Without a key the game runs on the built-in stub model. Pass GROQ_API_KEY or
# GEMINI_API_KEY with docker run -e to use a real model (remove --offline).
# Hosts such as Render pass the port in $PORT; the default stays 8000.
CMD ["sh", "-c", "loreweaver serve --offline --host 0.0.0.0 --port ${PORT:-8000}"]
