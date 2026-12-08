# ---------- Stage 1: builder (installs packages and gets the model) ----------
# Base image pinned to an exact version, so the build does not change under us.
FROM python:3.12.16-slim-trixie AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /build

# Packages go into a virtual env that we copy to the final stage.
# requirements.txt is copied first, so this slow layer stays cached when only code changes.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY src/ src/
COPY data/ data/
COPY artifacts/ artifacts/

# The commit that built this image. It is written into the model metadata,
# so /health proves exactly which version is running.
ARG GIT_SHA=local

# If the promotion gate exported a champion to artifacts/, package that exact model.
# Otherwise (first build, before any promotion) train the baseline here.
RUN if [ -f artifacts/model.joblib ]; then \
      mkdir -p models && cp artifacts/model.joblib artifacts/metadata.json models/; \
    else \
      python -m src.train.train --out models; \
    fi && \
    python -c "import json,sys; p='models/metadata.json'; m=json.load(open(p)); m['model_version']=sys.argv[1][:7]; json.dump(m,open(p,'w'),indent=2)" "$GIT_SHA"


# ---------- Stage 2: runtime (small, no build tools, no training data, not root) ----------
FROM python:3.12.16-slim-trixie AS runtime

LABEL org.opencontainers.image.title="churn-api" \
      org.opencontainers.image.description="AI381 churn prediction service"

ENV PATH="/opt/venv/bin:$PATH" \
    MODEL_DIR=/app/models \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Unprivileged user with a fixed UID, so Kubernetes can enforce runAsNonRoot.
RUN groupadd --system --gid 10001 app && \
    useradd --system --uid 10001 --gid app --no-create-home app

WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY --from=builder /build/models ./models
COPY src/ src/

USER 10001
EXPOSE 8000

# slim images have no curl, so the healthcheck uses Python's built-in urllib.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"]

CMD ["uvicorn", "src.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
