FROM python:3.12-alpine
WORKDIR /app
RUN pip install --no-cache-dir --only-binary=:all: websockets==16.0
COPY app.py .
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 65534:65534
EXPOSE 8765
CMD ["python", "app.py"]
