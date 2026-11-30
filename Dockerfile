FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server/ server/
COPY auth/ auth/
COPY runs-ui/ runs-ui/
COPY deploy/runs.py deploy/runs.py

RUN useradd --uid 1000 --create-home runs \
 && mkdir /data && chown runs /data \
 && printf '#!/bin/sh\nexec python /app/deploy/runs.py add-admin "$@"\n' > /usr/local/bin/add-admin \
 && printf '#!/bin/sh\nexec python /app/deploy/runs.py write-token\n' > /usr/local/bin/write-token \
 && chmod 755 /usr/local/bin/add-admin /usr/local/bin/write-token

USER runs
VOLUME /data
CMD ["python", "/app/deploy/runs.py", "serve"]
