FROM python:3.11-slim-bullseye

# Устанавливаем ffmpeg и библиотеки для Pillow/OpenCV
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libjpeg-dev \
    zlib1g-dev \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Копируем requirements и ставим зависимости
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Копируем код
COPY backend/ /app/backend/
COPY frontend/ /app/frontend/

# Создаём папки для данных
RUN mkdir -p /app/uploads /app/processed /app/published /app/thumbnails /app/music /app/logs

# Переменные окружения
ENV HOST=0.0.0.0
ENV PORT=10000
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app/backend

EXPOSE 10000

# Запуск
WORKDIR /app/backend
CMD ["python", "main.py"]