FROM python:3.11-slim
WORKDIR /gw
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY factorymind_gateway factorymind_gateway
COPY simulators simulators
COPY gateway.example.yaml gateway.yaml
VOLUME /gw/state
ENV GATEWAY_BUFFER=/gw/state/buffer.sqlite
CMD ["python", "-m", "factorymind_gateway", "--config", "gateway.yaml", "--status-file", "/gw/state/status.json"]
