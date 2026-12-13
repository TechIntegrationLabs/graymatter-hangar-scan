# Canonical runtime for judges.
#   docker build -f infra/Dockerfile -t hangar-scan .
# One scan of a mounted object (writes /runs/<name>):
#   docker run --rm -v "$PWD/objects:/objects:ro" -v "$PWD/runs:/runs" hangar-scan /objects/part.stl --out demo
# Upload service and viewer on http://localhost:8000 :
#   docker run --rm -p 8000:8000 -v "$PWD/runs:/runs" --entrypoint python hangar-scan \
#       -m uvicorn api.app:app --host 0.0.0.0 --port 8000

FROM node:24-slim AS web
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY assets/ /src/assets/
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libgomp1 libspatialindex-dev \
    && apt-get clean
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
COPY --from=web /src/web/dist ./web/dist
ENV HANGAR_RUNS_DIR=/runs PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
EXPOSE 8000
ENTRYPOINT ["python", "-m", "runner.scan"]
