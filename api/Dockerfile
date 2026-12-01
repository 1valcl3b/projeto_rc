FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app
WORKDIR /app
RUN pip install --no-cache-dir fastapi "uvicorn[standard]" mysql-connector-python "paho-mqtt>=2.0"
COPY comum /app/comum
COPY api/api.py api/dashboard.html ./
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000"]
