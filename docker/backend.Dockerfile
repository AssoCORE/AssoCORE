# ==============================================================================
# DEVELOPMENT STAGE
# ==============================================================================
FROM python:3.11-slim AS development
WORKDIR /app

# WeasyPrint renders documents (F10) with pango and harfbuzz. Fonts come with the app.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b libharfbuzz-subset0 libfontconfig1 \
    && rm -rf /var/lib/apt/lists/*

# Install uv for faster dependency management
RUN pip install --no-cache-dir uv

# Copy dependency files
COPY back/pyproject.toml back/uv.lock ./

# Install dependencies using uv
RUN uv pip install --system --no-cache -r pyproject.toml

# Set environment variables
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

# Expose port
EXPOSE 8000

# Run with auto-reload for development
# --no-access-log: uvicorn's own access log carries client IPs and query strings (search terms).
# app/main.py logs every request path-only instead.
# --timeout-graceful-shutdown: a reload otherwise waits for every open real-time
# stream to end, up to the token's 15 minutes (#424). Clients reconnect.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload", "--no-access-log", "--timeout-graceful-shutdown", "3"]

# ==============================================================================
# PRODUCTION STAGE
# ==============================================================================

# Stage 1: Dependencies
FROM python:3.11-slim AS deps
WORKDIR /app

# Install uv for faster dependency management
RUN pip install --no-cache-dir uv

# Copy dependency files
COPY back/pyproject.toml back/uv.lock ./

# Install dependencies using uv
RUN uv pip install --system --no-cache -r pyproject.toml

# Stage 2: Production
FROM python:3.11-slim AS production
WORKDIR /app

# WeasyPrint renders documents (F10) with pango and harfbuzz. Fonts come with the app.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b libharfbuzz-subset0 libfontconfig1 \
    && rm -rf /var/lib/apt/lists/*

# Copy installed dependencies from deps stage
COPY --from=deps /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=deps /usr/local/bin /usr/local/bin

# Copy application source
COPY back/app ./app

# Set environment variables
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

# Expose port
EXPOSE 8000

# Run uvicorn server (production - no reload)
# --no-access-log: see the development stage.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
