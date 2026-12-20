# agent-snare collector (full mode). Same base image as the lab's attacker.
FROM python:3.14.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /collector

COPY pyproject.toml ./
COPY app ./app
RUN pip install ".[test]"

COPY tests ./tests

RUN useradd --create-home collector
USER collector

EXPOSE 8000
# The factory reads its settings from the environment and refuses to start without SNARE_SECRET.
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
