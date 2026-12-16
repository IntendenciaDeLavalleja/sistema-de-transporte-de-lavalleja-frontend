FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends gdal-bin ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /workspace/processor
COPY requirements*.txt ./
RUN pip install -r requirements.lock.txt && pip freeze > /opt/requirements.resolved.txt
COPY app ./app
COPY tests ./tests
CMD ["python", "-m", "app.cli", "doctor"]
