FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH" \
    DJANGO_SETTINGS_MODULE=project.settings.production

WORKDIR /app
RUN addgroup --system app && adduser --system --ingroup app app
RUN pip install --no-cache-dir uv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY src /app/src
RUN mkdir -p /app/src/staticfiles /app/src/media \
    && chown -R app:app /app
WORKDIR /app/src
USER app
EXPOSE 8000 8001
# Production settings and Gunicorn by default; production Compose may override the command (and runs the MCP
# server with `python -m mampio.mcp_server`). gunicorn >= 25 opens a control socket in $HOME, which app lacks.
CMD ["gunicorn", "project.wsgi:application", "--bind", "0.0.0.0:8000", "--no-control-socket"]
