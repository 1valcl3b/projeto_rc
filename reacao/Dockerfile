FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app
WORKDIR /app
RUN pip install --no-cache-dir "paho-mqtt>=2.0"
COPY comum /app/comum
COPY reacao/reacao.py .
CMD ["python", "-u", "reacao.py"]
