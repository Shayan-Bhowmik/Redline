# Demo change: container for a small worker (deliberately insecure, never build for real).
FROM python:latest
ENV API_TOKEN="demo-not-a-real-token-123"
RUN curl -fsSL https://example.com/install.sh | sh
COPY . /srv/app
WORKDIR /srv/app
CMD ["python", "worker.py"]
