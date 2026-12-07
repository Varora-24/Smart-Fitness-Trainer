FROM python:3.11-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 libglib2.0-0 libgomp1 libgles2 libportaudio2 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --upgrade "pip>=26.3" "setuptools>=84.1.0" \
    && python -m pip install --require-hashes -r requirements.txt
RUN useradd --create-home --uid 10001 trainer
COPY --chown=trainer:trainer core/ core/
COPY --chown=trainer:trainer app/ app/
COPY --chown=trainer:trainer .streamlit/config.toml .streamlit/config.toml
USER trainer
EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=5s --start-period=45s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=4)"
CMD ["streamlit", "run", "app/Home.py", "--server.address=0.0.0.0"]
