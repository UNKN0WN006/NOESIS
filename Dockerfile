FROM node:22.16.0-bookworm-slim AS web
WORKDIR /build/frontend
COPY frontend/package*.json ./
RUN npm ci --ignore-scripts
COPY frontend/ ./
RUN npm run build

FROM python:3.13.5-slim-bookworm
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 NOESIS_DEMO_MODE=true HOST=0.0.0.0 PORT=8000 BOB_MODE=local
COPY backend/requirements-lock.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && groupadd --gid 10001 noesis && useradd --uid 10001 --gid 10001 --no-create-home noesis
COPY --chown=noesis:noesis backend/ ./backend/
COPY --from=web --chown=noesis:noesis /build/frontend/dist ./frontend/dist
USER noesis
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health',timeout=2).read()"
CMD ["python", "-m", "backend.main"]
