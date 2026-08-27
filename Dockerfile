FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY ota_platform ./ota_platform
RUN pip install --no-cache-dir .

COPY commands ./commands
COPY main.py run_backend.py streamlit_app.py ./

RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/data \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000
CMD ["uvicorn", "ota_platform.app:app", "--host", "0.0.0.0", "--port", "8000"]
