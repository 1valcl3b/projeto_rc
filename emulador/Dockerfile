FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app
WORKDIR /app
RUN pip install --no-cache-dir "paho-mqtt>=2.0" pillow
COPY comum /app/comum
COPY emulador/emulador.py .
ENTRYPOINT ["python", "-u", "emulador.py"]
CMD ["invasao"]
