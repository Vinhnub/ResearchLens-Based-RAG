FROM python:3.12-slim

WORKDIR /app
COPY libs/common /app/libs/common
COPY services/ingestion-worker /app/services/ingestion-worker

RUN pip install --no-cache-dir -e /app/libs/common -r /app/services/ingestion-worker/requirements.txt

ENV PYTHONPATH=/app/libs/common:/app/services/ingestion-worker
EXPOSE 8003

CMD ["uvicorn", "ingestion_service.main:app", "--host", "0.0.0.0", "--port", "8003"]
