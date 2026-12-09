# The scoring service (ADR 0013, step 5; D142, D149, D152, D158, D163). Build with `make image` (native architecture) or
# `make image-amd64`: both first download the registry's `production` version into build/bundle (D141), so the image
# holds exactly the registered bundle. No data, no training code paths are used, no secrets: the API key comes from
# the environment at run time (CREDIT_RISK_API_KEY), and the decision log lives in the volume /data.
# D163 (manager, 7 Dec): the patched 3.10 line, not 3.10.12 (last rebuilt August 2023); the 2,000-applicant check through
# the container decides whether anything changed. After the first build, pin the digest the build used (step 5 runbook).
FROM python:3.10-slim@sha256:6ff506466f8b1e981719b468cc0023b8ef000b983cdec0eafe119d01f379e31d

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src \
    CREDIT_RISK_SETTINGS=/app/configs/serving.yaml \
    CREDIT_RISK_WORKERS=2 \
    CREDIT_RISK_JSON_LOG=1

WORKDIR /app

# The locked serving closure, without CatBoost's plotting dependencies (requirements-serve.txt)
COPY requirements-serve.txt .
RUN pip install --no-deps -r requirements-serve.txt

COPY src/credit_risk ./src/credit_risk
# The leakage table names the application columns the features read; bundle.load checks them against the bundle
COPY configs/feature_availability.csv configs/serving_limits.json ./configs/
COPY docker/serving.yaml ./configs/serving.yaml
COPY build/bundle ./bundle

# COPY keeps the build machine's file modes; a file that is 600 there cannot be read by the non-root user (7 Dec:
# PermissionError on api.py). Make the code, settings and bundle world-readable and read-only, whatever the checkout.
RUN chmod -R a+rX,go-w /app && useradd --uid 10001 --create-home app && mkdir -p /data && chown app /data
USER app
VOLUME /data
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"

# Workers: D149 (CatBoost on one thread each; as many workers as CPUs). The service refuses to start without a key.
CMD ["sh", "-c", "exec python -m credit_risk.serve.api --host 0.0.0.0 --port 8000 --workers \"$CREDIT_RISK_WORKERS\" --settings \"$CREDIT_RISK_SETTINGS\""]
