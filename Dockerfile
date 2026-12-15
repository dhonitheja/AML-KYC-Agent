FROM python:3.12-slim AS base
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN useradd --system --uid 10001 app && mkdir -p /app/state && chown app /app/state

FROM base AS investigator
COPY investigator.py private_model.py llm.py grounding.py watchlist.py eval_investigator.py ./
COPY tests/eval/scenarios.json ./tests/eval/scenarios.json
COPY tests/egress_check.py ./tests/egress_check.py
USER app
ENTRYPOINT ["python", "-u", "investigator.py"]

FROM base AS application
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng && rm -rf /var/lib/apt/lists/*
COPY requirements-api.txt .
RUN pip install --no-cache-dir -r requirements-api.txt
COPY *.py console.html ./
COPY watchlists/sample.xml ./watchlists/sample.xml
COPY sql ./sql
COPY tests ./tests
USER app
ENTRYPOINT ["python", "-u", "pipeline.py"]
