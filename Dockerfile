# One image for the setup step, the MCP server and the API. docker-compose.yml picks the command.
FROM python:3.13-slim
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY backend backend
COPY evals/results evals/results
RUN useradd app && mkdir data && chown app data
USER app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
