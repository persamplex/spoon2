FROM python:3.12-alpine
WORKDIR /app
RUN pip install --no-cache-dir --only-binary=:all: websockets==16.0
COPY app.py device_admin.py device_registry.py device_presence.py panel.py trace_log.py ./
COPY web ./web
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN mkdir /data && chown 65534:65534 /data
USER 65534:65534
EXPOSE 8765
CMD ["python", "app.py"]
