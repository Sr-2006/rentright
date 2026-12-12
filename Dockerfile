FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-kan \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt requirements-kannada.txt ./
RUN pip install --no-cache-dir -r requirements.txt
ARG WITH_KANNADA=1
RUN if [ "$WITH_KANNADA" = "1" ]; then pip install --no-cache-dir -r requirements-kannada.txt; fi
COPY . .
ENV PORT=8000
EXPOSE 8000
CMD ["python", "-m", "api.main"]
