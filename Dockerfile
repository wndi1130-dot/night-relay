# 공개 시연판. 시험 단계가 실패하면 배포 이미지도 만들어지지 않는다.
FROM python:3.13-slim AS base
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY app/requirements-web.txt app/requirements.lock /tmp/
RUN pip install -r /tmp/requirements-web.txt -c /tmp/requirements.lock
COPY app /srv/app

FROM base AS check
RUN pip install pytest -c /tmp/requirements.lock
RUN python -m pytest -q -p no:cacheprovider app/tests/test_lounge.py app/tests/test_relay_chain.py \
    app/tests/test_receipts.py app/tests/test_core_invariants.py && touch /tested

FROM base
COPY --from=check /tested /tested
RUN rm -rf /srv/app/tests /srv/app/tools /srv/app/native
USER nobody
CMD exec uvicorn --factory app.lounge:build --host 0.0.0.0 --port ${PORT:-8080} --no-access-log --timeout-graceful-shutdown 5
