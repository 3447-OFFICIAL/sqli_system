# Stage 1: Build Frontend
FROM node:24-slim AS frontend-builder
WORKDIR /app/frontend
COPY frontend-simple/package*.json ./
RUN npm ci
COPY frontend-simple/ .
RUN npm run build

# Stage 2: Production Backend
FROM python:3.11-slim
WORKDIR /app

# System dependencies for scientific libs
RUN apt-get update && apt-get install -y \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Python dependencies. CPU-only torch unless told otherwise: the default Linux wheel adds several GB of CUDA.
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
COPY requirements.txt .
RUN pip install --no-cache-dir -U pip setuptools \
    && pip install --no-cache-dir "$(grep '^torch==' requirements.txt)" --index-url "$TORCH_INDEX" \
    && pip install --no-cache-dir -r requirements.txt

# Copy backend code
COPY . /app/

# Copy built frontend assets to a directory served by FastAPI
# Create static dir if it doesn't exist
RUN mkdir -p /app/static
COPY --from=frontend-builder /app/frontend/dist /app/static

# Run as an ordinary user; only the decision log's folder is writable. The older ensemble caches in its home.
RUN useradd --uid 10001 --create-home aegis && mkdir -p /app/logs && chown aegis /app/logs
USER aegis

# Expose port
EXPOSE 8000

# Environment variables
ENV PYTHONPATH=/app
# The SQL-SemantiGuard model is not in the image: mount it here (see docker-compose.yml).
ENV AEGIS_MODEL_DIR=/app/models
ENV DASHBOARD_DIR=/app/static
ENV DATABASE_URL=sqlite:////app/logs/decisions.db

# Start command
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
