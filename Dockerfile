# Railway selects a reusable service stage via the non-secret RUNTIME_TARGET ARG.
# The default retains the former all-in-one image for compatibility smoke tests.
ARG RUNTIME_TARGET=legacy-railway
FROM node:24-bookworm-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
COPY shared/package.json ./shared/package.json
COPY backend/package.json ./backend/package.json
COPY webapp/package.json ./webapp/package.json
RUN npm ci --ignore-scripts
COPY shared ./shared
COPY backend/src ./backend/src
COPY backend/tsconfig.json ./backend/tsconfig.json
COPY webapp ./webapp
RUN npm run build

FROM node:24-bookworm-slim AS node-dependencies
WORKDIR /app
COPY package.json package-lock.json ./
COPY shared/package.json ./shared/package.json
COPY backend/package.json ./backend/package.json
COPY webapp/package.json ./webapp/package.json
RUN npm ci --omit=dev --ignore-scripts --workspace backend --workspace shared && npm cache clean --force

FROM python:3.13-slim-bookworm AS python-dependencies
COPY ml/requirements*.txt /tmp/
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --upgrade -r /tmp/requirements-build.txt \
    && /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt \
    && /opt/venv/bin/python -m pip check \
    && /opt/venv/bin/python -m pip uninstall -y pip setuptools

# EC2 targets reuse the existing workspace build; the default Railway target stays last.
FROM node:24-bookworm-slim AS ec2-api
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* /usr/local/lib/node_modules/npm /opt/yarn* \
       /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/yarn /usr/local/bin/yarnpkg
WORKDIR /app
ENV NODE_ENV=production PORT=5000 NODE_OPTIONS=--max-old-space-size=192
COPY --from=node-dependencies /app/node_modules ./node_modules
COPY package.json ./
COPY --from=build /app/shared/package.json ./shared/package.json
COPY --from=build /app/shared/dist ./shared/dist
COPY --from=build /app/backend/dist ./backend/dist
USER node
EXPOSE 5000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD node -e "fetch('http://127.0.0.1:'+process.env.PORT+'/api/health',{signal:AbortSignal.timeout(4000)}).then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD ["node", "backend/dist/server.js"]

FROM caddy:2-alpine AS ec2-web
COPY --from=build /app/webapp/dist /srv
COPY deploy/ec2/Caddyfile /etc/caddy/Caddyfile
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD wget -q --spider http://127.0.0.1:8081/health || exit 1

FROM python:3.13-slim-bookworm AS ec2-python-dependencies
ARG ML_INSTALL_TORCH=false
COPY ml/requirements*.txt /tmp/
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --upgrade -r /tmp/requirements-build.txt \
    && /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements-inference.txt \
    && if [ "$ML_INSTALL_TORCH" = true ]; then /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt; fi \
    && /opt/venv/bin/python -m pip check \
    && /opt/venv/bin/python -m pip uninstall -y pip setuptools

FROM python:3.13-slim-bookworm AS ec2-ml
RUN python -m pip uninstall -y pip setuptools
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends libstdc++6 libatomic1 libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 investing && useradd --uid 10001 --gid investing --no-create-home investing
WORKDIR /app
ENV PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 \
    MALLOC_ARENA_MAX=2
COPY --from=ec2-python-dependencies /opt/venv /opt/venv
COPY shared/contracts.ts ./shared/contracts.ts
# Whitelist inference/operations modules. Training/research entrypoints and data stay out.
COPY ml/common.py ml/store.py ml/features.py ml/artifact.py ml/lstm_inference.py \
    ml/forecast.py ml/evaluation.py ml/selection.py ml/pipeline.py ml/daily.py \
    ml/ingestion.py ml/provider.py ml/publication.py ml/backup.py ml/job_lock.py \
    ml/json_store.py ml/anomaly_reviews.py ml/forecast_v2.py ml/config.json ./ml/
COPY ml/reviews ./ml/reviews
COPY ml/multihorizon/__init__.py ml/multihorizon/data.py ml/multihorizon/features.py \
    ml/multihorizon/models.py ml/multihorizon/live.py ml/multihorizon/registry.py \
    ml/multihorizon/objective_features.py ml/multihorizon/objective_models.py \
    ml/multihorizon/objective_live.py ml/multihorizon/objective_registry.py \
    ml/multihorizon/objective_statistics.py ./ml/multihorizon/
COPY deploy/railway/runtime.py ./deploy/railway/runtime.py
COPY deploy/ec2/*.py ./deploy/ec2/
USER 10001:10001
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "deploy/ec2/runtime.py", "--healthcheck"]
CMD ["python", "deploy/ec2/runtime.py"]

FROM ec2-api AS railway-backend
ENV BIND_HOST=:: FORECAST_PROVIDER=http TRUST_EDGE_PROXY=true TRUST_RAILWAY_PROXY=false

FROM nginx:stable-alpine AS railway-frontend
ENV PORT=8080 NGINX_ENVSUBST_FILTER="^(PORT|BACKEND_HOST|BACKEND_PORT|NGINX_LOCAL_RESOLVERS)$" \
    NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1
COPY --from=build /app/webapp/dist /usr/share/nginx/html
COPY deploy/railway/nginx.conf.template /etc/nginx/templates/default.conf.template
COPY deploy/railway/frontend-entrypoint.sh /docker-entrypoint.d/25-validate-upstream.sh
RUN chmod 755 /docker-entrypoint.d/25-validate-upstream.sh
STOPSIGNAL SIGQUIT
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD wget -q --spider "http://127.0.0.1:$PORT/health" || exit 1

FROM ec2-ml AS railway-ml
USER root
RUN apt-get update && apt-get install -y --no-install-recommends tini gosu \
    && rm -rf /var/lib/apt/lists/*
COPY deploy/railway/ml_service.py deploy/railway/publications.py deploy/railway/import_bundle.py \
    deploy/railway/data_dir.py ./deploy/railway/
COPY deploy/railway/entrypoint.sh ./deploy/railway/entrypoint.sh
RUN chmod 755 deploy/railway/entrypoint.sh
ENV PORT=8080 ML_DAILY_ENABLED=false ML_MINUTE_ENABLED=false
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=4s --start-period=60s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ['PORT']+'/health',timeout=3)"
ENTRYPOINT ["/usr/bin/tini", "--", "/bin/sh", "/app/deploy/railway/entrypoint.sh"]
CMD ["python", "deploy/railway/ml_service.py"]

FROM python:3.13-slim-bookworm AS legacy-railway
RUN python -m pip uninstall -y pip setuptools
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends tini gosu libstdc++6 libatomic1 libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 investing && useradd --uid 10001 --gid investing --no-create-home investing
COPY --from=build /usr/local/bin/node /usr/local/bin/node
COPY --from=python-dependencies /opt/venv /opt/venv
WORKDIR /app
ENV NODE_ENV=production PORT=8080 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH" WEB_DIST_PATH=/app/webapp/dist \
    ML_DATABASE_PATH=/data/ml/lifecycle.sqlite3 PREDICTIONS_EXPORT_PATH=/data/ml/predictions.json \
    ML_DAILY_ENABLED=true ML_MINUTE_ENABLED=false OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
    FORECASTS_EXPORT_PATH=/data/ml/forecasts-v2.json FORECAST_REGISTRY_PATH=/data/ml/registry-v2/registry.json \
    ML_OBJECTIVES_ENABLED=false OBJECTIVE_REGISTRY_PATH=/data/ml/objective-registry/registry.json \
    OBJECTIVE_FORECASTS_EXPORT_PATH=/data/ml/objective-forecasts.json
COPY package.json ./
COPY --from=node-dependencies /app/node_modules ./node_modules
COPY --from=build /app/shared/package.json /app/shared/contracts.ts ./shared/
COPY --from=build /app/shared/dist ./shared/dist
COPY --from=build /app/backend/dist ./backend/dist
COPY --from=build /app/webapp/dist ./webapp/dist
COPY ml/*.py ml/config.json ./ml/
COPY ml/multihorizon ./ml/multihorizon
COPY ml/reviews ./ml/reviews
COPY deploy/railway ./deploy/railway
RUN chmod 755 deploy/railway/entrypoint.sh
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["node", "deploy/railway/healthcheck.mjs"]
# The entrypoint only initializes volume ownership as root, then drops privileges.
ENTRYPOINT ["/usr/bin/tini", "--", "/bin/sh", "/app/deploy/railway/entrypoint.sh"]
CMD ["python", "deploy/railway/runtime.py"]

FROM ${RUNTIME_TARGET} AS runtime
