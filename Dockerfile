FROM rust:1.94-slim-bookworm AS engine
WORKDIR /build
RUN apt-get update && apt-get install -y --no-install-recommends python3-venv && \
    python3 -m venv /tools && /tools/bin/pip install --no-cache-dir maturin==1.16.0
COPY engine/Cargo.toml engine/Cargo.lock engine/pyproject.toml ./
COPY engine/src ./src
RUN /tools/bin/maturin build --release --locked -i /tools/bin/python --out /wheels

FROM python:3.12-slim
WORKDIR /app

# system packages and Python deps before the code, so a code-only push reuses these layers
RUN apt-get update -o Acquire::Check-Valid-Until=false && \
    apt-get install -y libpq-dev ffmpeg && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --from=engine /wheels/*.whl /tmp/
RUN pip install --no-cache-dir --no-deps /tmp/photoaura_engine-*.whl && \
    python -c "import photoaura_engine" && rm /tmp/photoaura_engine-*.whl

COPY server /app/

# Run migrations then start the application
RUN chmod +x /app/entrypoint.sh
CMD ["/app/entrypoint.sh"]
