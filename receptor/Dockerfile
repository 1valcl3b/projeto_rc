FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app
WORKDIR /app
RUN pip install --no-cache-dir "paho-mqtt>=2.0" mysql-connector-python
COPY comum /app/comum
COPY receptor/receptor.py receptor/verificar.py ./
CMD ["python", "-u", "receptor.py"]
