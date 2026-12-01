FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
# PyTorch so CPU (menor, e e o caso da Raspberry Pi)
RUN pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu
COPY deteccao/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY comum /app/comum
COPY deteccao/deteccao.py .
CMD ["python", "-u", "deteccao.py"]
