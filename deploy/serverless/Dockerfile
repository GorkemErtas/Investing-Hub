FROM public.ecr.aws/lambda/python:3.13
RUN dnf upgrade -y --refresh --releasever=latest && dnf clean all
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
WORKDIR ${LAMBDA_TASK_ROOT}
COPY deploy/serverless/requirements.txt deploy/serverless/requirements.txt
COPY ml/requirements-build.txt ml/requirements-build.txt
RUN python -m pip install --no-cache-dir --upgrade -r ml/requirements-build.txt \
    && python -m pip install --no-cache-dir -r deploy/serverless/requirements.txt \
    && python -m pip check \
    && python -m pip uninstall -y pip setuptools
COPY shared/contracts.ts shared/contracts.ts
COPY ml/anomaly_reviews.py ml/anomaly_reviews.py
COPY ml/reviews/historical_price_movements.json ml/reviews/historical_price_movements.json
COPY ml/artifact.py ml/backup.py ml/common.py ml/daily.py ml/evaluation.py ml/features.py ml/forecast.py ml/ingestion.py ml/job_lock.py ml/json_store.py ml/lstm_inference.py ml/provider.py ml/publication.py ml/selection.py ml/store.py ml/pipeline.py ml/config.json ml/
COPY ml/multihorizon/__init__.py ml/multihorizon/data.py ml/multihorizon/features.py ml/multihorizon/registry.py ml/multihorizon/live.py ml/multihorizon/models.py ml/multihorizon/objective_features.py ml/multihorizon/objective_registry.py ml/multihorizon/objective_live.py ml/multihorizon/objective_models.py ml/multihorizon/objective_statistics.py ml/multihorizon/
COPY deploy/ec2/artifacts.py deploy/ec2/artifacts.py
COPY deploy/serverless/runtime.py deploy/serverless/storage.py deploy/serverless/inference.py deploy/serverless/prefetch.py deploy/serverless/daily_task.py deploy/serverless/
CMD ["deploy.serverless.runtime.lambda_handler"]
