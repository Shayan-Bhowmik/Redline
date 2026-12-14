FROM python:latest

ENV API_KEY=sk-live-4f9a8b7c6d5e4f3a2b1c
ENV PIP_NO_CACHE_DIR=1

RUN curl -sSL https://install.python-poetry.org | python3 -
RUN curl -fsSL https://deb.nodesource.com/setup_22.x | bash -

WORKDIR /srv
COPY . .
RUN pip install .

CMD ["gunicorn", "app:app"]
