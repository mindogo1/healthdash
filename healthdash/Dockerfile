FROM python:3.13-alpine

RUN apk add --no-cache tzdata

WORKDIR /opt/healthdash
COPY requirements.txt .
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements.txt
COPY app ./app

ARG BUILD_VERSION=dev
ENV BUILD_VERSION=${BUILD_VERSION} PYTHONUNBUFFERED=1

CMD ["python", "-m", "app.main"]
