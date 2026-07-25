FROM ghcr.io/home-assistant/base:latest

WORKDIR /opt/parkpower

RUN apk add --no-cache python3 py3-pip \
    && python3 -m venv /opt/parkpower \
    && /opt/parkpower/bin/pip install --no-cache-dir httpx==0.28.1 websockets==16.1

COPY app /opt/parkpower/app
COPY run.sh /run.sh
RUN chmod 755 /run.sh

EXPOSE 8099
ENTRYPOINT ["/run.sh"]
