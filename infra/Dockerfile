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
WORKDIR /app
# Open3D needs libGL and libEGL even with no display; the list is shared with the CI workflow
COPY infra/apt-packages.txt /tmp/apt-packages.txt
RUN apt-get update \
    && tr -d '\r' < /tmp/apt-packages.txt | xargs apt-get install -y --no-install-recommends \
    && apt-get clean && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
# The build lists any shared library Open3D cannot find, then fails here, not at the first scan.
RUN pip install --no-cache-dir -r requirements.txt \
    && (find /usr/local/lib/python3.12/site-packages/open3d -name "*.so*" -exec ldd {} + 2>/dev/null \
        | grep "not found" | sort -u || true) \
    && python -c "import open3d, fcl, small_gicp, rtree, manifold3d, numba, trimesh; print('native imports ok')"
COPY . .
COPY --from=web /src/web/dist ./web/dist
ENV HANGAR_RUNS_DIR=/runs PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
EXPOSE 8000
ENTRYPOINT ["python", "-m", "runner.scan"]
