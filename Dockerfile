FROM python:3.11-slim

RUN apt-get update && apt-get install -y ffmpeg && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ backend/
COPY frontend/ frontend/

RUN mkdir -p backend/uploads backend/processed backend/published backend/thumbnails backend/music backend/logs

ENV PYTHONPATH=/app/backend
ENV HOST=0.0.0.0
ENV PORT=10000

EXPOSE 10000

CMD ["python", "backend/main.py"]