FROM python:3.12-alpine
WORKDIR /app
RUN pip install --no-cache-dir --only-binary=:all: websockets==16.0 aiohttp==3.14.5
ENV TIKTOKEN_CACHE_DIR=/opt/tokens
RUN pip install --no-cache-dir --only-binary=:all: tiktoken==0.14.0 jsonschema==4.25.1 \
    && python -c "import tiktoken; tiktoken.get_encoding('o200k_base')"
COPY *.py chat_learning.js menu.js ai_scan.js ./
COPY api ./api
COPY web ./web
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN mkdir /data && chown 65534:65534 /data
USER 65534:65534
EXPOSE 8765 8766
CMD ["python", "app.py"]
