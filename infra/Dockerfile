# Canonical runtime for judges: docker build -f infra/Dockerfile -t hangar-scan .
FROM python:3.12-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libgomp1 libspatialindex-dev \
    && apt-get clean
WORKDIR /app
COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY . .
ENV HANGAR_RUNS_DIR=/runs PYTHONUNBUFFERED=1
# Full run of a mounted object:
#   docker run --rm -v $PWD/objects:/objects:ro -v $PWD/runs:/runs hangar-scan /objects/part.stl --out demo
ENTRYPOINT ["python", "-m", "runner.scan"]
