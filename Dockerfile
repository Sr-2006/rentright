FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-eng \
    tesseract-ocr-kan \
    tesseract-ocr-hin \
    tesseract-ocr-tel \
    tesseract-ocr-tam \
    tesseract-ocr-mal \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt requirements-translation.txt ./
RUN pip install --no-cache-dir -r requirements.txt

ARG WITH_TRANSLATION=0
RUN if [ "$WITH_TRANSLATION" = "1" ]; then pip install --no-cache-dir -r requirements-translation.txt; fi

COPY . .

RUN useradd --create-home --uid 10001 rentright \
    && mkdir -p /app/.cache \
    && chown -R rentright:rentright /app
USER rentright

ENV PORT=8000
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" || exit 1

CMD ["python", "-m", "api.main"]
