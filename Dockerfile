# syntax=docker/dockerfile:1
# Contract checker image. The default command runs one search; a worker overrides the command.
# For the mini version the SQLite database is baked in, so rebuild after data changes.

FROM python:3.11-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 HF_HOME=/opt/hf
RUN python -m venv /opt/venv
# Pinned to the versions used in local development. CPU-only torch keeps the image smaller.
RUN /opt/venv/bin/pip install torch==2.16.0 --index-url https://download.pytorch.org/whl/cpu
RUN /opt/venv/bin/pip install sentence-transformers==6.3.0 transformers==5.27.1 numpy==2.4.6
RUN /opt/venv/bin/pip install langgraph==1.3.5 langchain-core==1.9.6 langchain-anthropic==1.9.3 anthropic==2.23.0 langchain-google-genai==4.6.1 boto3==1.45.5 pypdf==7.4.2 rich==15.0.0 python-dotenv pyyaml "langgraph-checkpoint-sqlite>=3,<4" "psycopg[binary]>=3.2,<4"
# Bake the embedding model in, so new tasks start without downloading it.
RUN /opt/venv/bin/python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-en-v1.5')"

FROM python:3.11-slim
ENV PATH=/opt/venv/bin:$PATH PYTHONPATH=/app/src PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    HF_HOME=/opt/hf HF_HUB_OFFLINE=1
RUN useradd --uid 10001 --no-create-home app
COPY --from=build /opt/venv /opt/venv
COPY --from=build /opt/hf /opt/hf
WORKDIR /app
# Explicit copies: .env, raw PDFs and data/eval never enter the image.
COPY src/ src/
COPY scripts/explain_search.py scripts/
COPY db/app.sqlite db/
# The command line writes here (chat memory, traces, files to ingest).
RUN mkdir -p inbox traces && chown 10001 db inbox traces
USER 10001
ENTRYPOINT ["python"]
CMD ["scripts/explain_search.py", "What does an hour of a senior engineer's time cost?", "R", "2020-06-15"]
