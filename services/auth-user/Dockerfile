FROM python:3.12-slim

WORKDIR /app
COPY libs/common /app/libs/common
COPY services/auth-user /app/services/auth-user

RUN pip install --no-cache-dir -e /app/libs/common -r /app/services/auth-user/requirements.txt

ENV PYTHONPATH=/app/libs/common:/app/services/auth-user
EXPOSE 8001

CMD ["uvicorn", "auth_service.main:app", "--host", "0.0.0.0", "--port", "8001"]
