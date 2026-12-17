FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# OCR (with Indian-language packs for scanned manuals) for HMI screens / thermal-image labels, ffmpeg for non-WAV audio (mp3, m4a, webm voice notes)
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr ffmpeg fonts-dejavu-core \
    tesseract-ocr-hin tesseract-ocr-mar tesseract-ocr-mal tesseract-ocr-tam tesseract-ocr-tel tesseract-ocr-kan tesseract-ocr-ben tesseract-ocr-guj \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app/backend

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ .
COPY data/ /app/data/

ENV DATA_DIR=/app/data STORAGE_DIR=/app/storage
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
