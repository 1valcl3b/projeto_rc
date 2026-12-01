FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app
WORKDIR /app
RUN pip install --no-cache-dir "paho-mqtt>=2.0"
COPY comum /app/comum
COPY esp32/esp32.py .
CMD ["python", "-u", "esp32.py"]
