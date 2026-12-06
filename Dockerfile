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

# With GEMINI_API_KEY or GROQ_API_KEY set (and LW_PROVIDER / LW_MODEL if wanted) the game uses the real
# model; without a key it falls back to the built-in stub model. Hosts such as Railway set $PORT.
CMD ["sh", "-c", "if [ -n \"$GEMINI_API_KEY$GROQ_API_KEY\" ]; then MODE=; else MODE=--offline; fi; exec loreweaver serve $MODE --host 0.0.0.0 --port ${PORT:-8000}"]
