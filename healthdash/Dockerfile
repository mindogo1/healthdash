FROM python:3.13-alpine

RUN apk add --no-cache tzdata

WORKDIR /opt/healthdash
COPY requirements.txt .
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements.txt
COPY app ./app

# Home Assistant passes the version from config.yaml; elsewhere this one counts. Keep them the same.
ARG BUILD_VERSION=2.11.0
ENV BUILD_VERSION=${BUILD_VERSION} PYTHONUNBUFFERED=1

CMD ["python", "-m", "app.main"]
