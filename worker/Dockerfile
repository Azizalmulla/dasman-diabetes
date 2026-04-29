FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY backend/pyproject.toml ./backend/pyproject.toml
COPY backend/src ./backend/src
COPY worker/pyproject.toml ./worker/pyproject.toml
COPY worker/src ./worker/src
RUN pip install --no-cache-dir --upgrade pip \
  && pip install --no-cache-dir ./backend \
  && pip install --no-cache-dir "./worker[dev]"

COPY docs /docs
COPY worker ./worker

CMD ["arq", "dasman_worker.main.WorkerSettings"]
