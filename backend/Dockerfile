FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr && rm -rf /var/lib/apt/lists/*
WORKDIR /srv/backend
COPY backend/pyproject.toml ./
# Install the dependencies listed in pyproject.toml first, so code changes don't reinstall them.
RUN python -c "import tomllib;print('\n'.join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))" > /tmp/deps \
 && pip install --no-cache-dir -r /tmp/deps
COPY backend/ ./
COPY demo/files /srv/demo/files
RUN useradd -m app && mkdir -p /srv/data /srv/models && chown app /srv/data /srv/models
USER app
ENV DATA_DIR=/srv/data MODELS_DIR=/srv/models PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
