FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8000
ENV OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 ca-certificates && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml evaluation-requirements.txt ./
RUN python -m pip install --no-cache-dir --disable-pip-version-check -r evaluation-requirements.txt
COPY src/catalogiq/demo.html ./src/catalogiq/
COPY src/catalogiq/*.py ./src/catalogiq/
COPY src/catalogiq/retrieval/*.py ./src/catalogiq/retrieval/
RUN python -m pip install --no-cache-dir --disable-pip-version-check . && python -m pip check
COPY examples/storefront.json examples/stationery.json ./examples/
# Download only the pinned English model and persist two verified synthetic indexes.
RUN python -m catalogiq.demo_assets --download --out /app/demo-assets || \
    (sleep 4 && python -m catalogiq.demo_assets --download --out /app/demo-assets)
ENV CATALOGIQ_DEMO_ROOT=/app/demo-assets CATALOGIQ_MODEL_ROOT=/app/models
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ['PORT']+'/health',timeout=3).close()"
CMD ["sh", "-c", "exec python -m uvicorn catalogiq.api:app --host 0.0.0.0 --port \"$PORT\""]
