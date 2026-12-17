FROM python:3.12-slim-bookworm

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Install dependencies during image creation.
COPY requirements.txt .

RUN python -m pip install --no-cache-dir -r requirements.txt

# Create an unprivileged application user.
RUN groupadd --gid 10001 appuser \
    && useradd --uid 10001 \
        --gid 10001 \
        --create-home appuser \
    && chown appuser:appuser /app

# Copy application code, sample data and tests.
COPY --chown=appuser:appuser src ./src
COPY --chown=appuser:appuser data ./data
COPY --chown=appuser:appuser tests ./tests
COPY --chown=appuser:appuser eval ./eval

USER appuser

# Document the application port.
EXPOSE 8000

# Start the API server.
CMD ["python", "-m", "uvicorn", "src.api:app", "--host", "0.0.0.0", "--port", "8000"]