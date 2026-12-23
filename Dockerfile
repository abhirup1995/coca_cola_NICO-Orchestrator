# ---------------------------------------------------------------------------
# Stage 1: build the dashboard SPA. The output is copied into the Python
# image below and served by FastAPI when ENABLE_DASHBOARD is true.
# ---------------------------------------------------------------------------
FROM mcr.microsoft.com/devcontainers/javascript-node:20-bookworm AS frontend-build
WORKDIR /build
COPY frontend/package*.json ./frontend/
RUN cd frontend && npm install --no-audit --no-fund
COPY frontend/ ./frontend/
# Vite outDir is configured to '../src/static' so the bundle lands here:
RUN cd frontend && npm run build

# ---------------------------------------------------------------------------
# Stage 2: orchestrator runtime
# ---------------------------------------------------------------------------
# Use an MCR-hosted Python 3.12 image to avoid Docker Hub pulls in local and ACR builds.
FROM mcr.microsoft.com/devcontainers/python:3.12-bookworm

RUN apt-get update \
  && apt-get install -y --no-install-recommends ca-certificates \
  && update-ca-certificates \
  && rm -rf /var/lib/apt/lists/*

# Create and activate a virtual environment for Python deps
WORKDIR /app
RUN python3 -m venv .venv
ENV PATH="/app/.venv/bin:$PATH"

# Install Python requirements
COPY requirements.txt .
RUN pip install --upgrade pip \
    && pip install -r requirements.txt

# Copy app code, expose port, and launch
COPY . .
# Copy the pre-built dashboard bundle from the frontend stage. When
# ENABLE_DASHBOARD is false this is unused; when true, FastAPI serves it.
COPY --from=frontend-build /build/src/static ./src/static
EXPOSE 8080
ENV PYTHONPATH="/app/src"
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080"]