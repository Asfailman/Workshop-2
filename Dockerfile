FROM python:3.11-slim

WORKDIR /app

# System libraries required by soundfile / audio processing and container healthcheck
RUN apt-get update && apt-get install -y --no-install-recommends \
    libsndfile1 \
    ffmpeg \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies first for better Docker layer caching
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# Copy backend and AI modules
COPY AI /app/AI
COPY module_1_back_end /app/module_1_back_end

# Directory where ./models is mounted at runtime
RUN mkdir -p /app/models

ENV PYTHONPATH=/app:/app/module_1_back_end \
    PYTHONUNBUFFERED=1

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:8000/api/v1/health || exit 1

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
