# Build from the repository root: docker build -f backend/Dockerfile .
FROM python:3.12-slim AS build
WORKDIR /src
ENV PIP_NO_CACHE_DIR=1 HF_HOME=/models
RUN python -m venv /venv
ENV PATH=/venv/bin:$PATH
# The CPU build of PyTorch is several gigabytes smaller than the default one.
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu
COPY ml/pyproject.toml ml/pyproject.toml
COPY ml/memoryos_ml ml/memoryos_ml
RUN pip install ./ml \
      https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl
# Models are part of the image, so containers start without reaching the Hugging Face Hub.
RUN python -c "from memoryos_ml.models import get_models; get_models().warm_up()"
COPY backend/pyproject.toml backend/pyproject.toml
COPY backend/app backend/app
RUN pip install "./backend[llm]"

FROM python:3.12-slim
RUN useradd --create-home --uid 1000 app
COPY --from=build /venv /venv
COPY --from=build --chown=app /models /models
WORKDIR /srv
COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY backend/start.sh ./
ENV PATH=/venv/bin:$PATH HF_HOME=/models HF_HUB_OFFLINE=1 PYTHONUNBUFFERED=1 ENVIRONMENT=production
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
  CMD python -c "import os,urllib.request as r; r.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\",\"8000\")}/api/v1/health')"
CMD ["sh", "start.sh"]
