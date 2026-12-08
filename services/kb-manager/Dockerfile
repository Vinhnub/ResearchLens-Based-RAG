FROM python:3.12-slim

WORKDIR /app
COPY libs/common /app/libs/common
COPY services/kb-manager /app/services/kb-manager

RUN pip install --no-cache-dir -e /app/libs/common -r /app/services/kb-manager/requirements.txt

ENV PYTHONPATH=/app/libs/common:/app/services/kb-manager
EXPOSE 8002

CMD ["uvicorn", "kb_service.main:app", "--host", "0.0.0.0", "--port", "8002"]
