FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8000
COPY pyproject.toml ./
COPY src/catalogiq/demo.html ./src/catalogiq/
COPY src/catalogiq/*.py ./src/catalogiq/
COPY src/catalogiq/retrieval/*.py ./src/catalogiq/retrieval/
RUN python -m pip install --no-cache-dir --disable-pip-version-check . && python -m pip check
COPY examples/storefront.json examples/stationery.json ./examples/
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ['PORT']+'/health',timeout=3).close()"
CMD ["sh", "-c", "exec python -m uvicorn catalogiq.api:app --host 0.0.0.0 --port \"$PORT\""]
