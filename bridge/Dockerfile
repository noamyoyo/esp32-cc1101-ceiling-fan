FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir "paho-mqtt>=2.0"
COPY fan_protocol.py bridge.py ./
CMD ["python", "-u", "bridge.py"]
