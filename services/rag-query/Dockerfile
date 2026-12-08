FROM python:3.12-slim

WORKDIR /app
COPY libs/common /app/libs/common
COPY services/rag-query /app/services/rag-query

RUN pip install --no-cache-dir -e /app/libs/common -r /app/services/rag-query/requirements.txt

ENV PYTHONPATH=/app/libs/common:/app/services/rag-query
EXPOSE 8004

CMD ["uvicorn", "rag_service.main:app", "--host", "0.0.0.0", "--port", "8004"]
