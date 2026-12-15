FROM python:3.12-alpine
WORKDIR /app
RUN pip install --no-cache-dir --only-binary=:all: websockets==16.0 aiohttp==3.14.5
COPY *.py chat_learning.js menu.js ./
COPY api ./api
COPY web ./web
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN mkdir /data && chown 65534:65534 /data
USER 65534:65534
EXPOSE 8765 8766
CMD ["python", "app.py"]
