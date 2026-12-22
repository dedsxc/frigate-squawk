FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install .

RUN useradd --system --uid 10001 --no-create-home squawk
USER 10001

# No secrets here: the config file is mounted, passwords come from env vars at runtime.
ENV SQUAWK_CONFIG=/config/config.yml

# The code default is the safe http.bind 127.0.0.1:8080, which a published port cannot
# reach. In a container, set "bind: 0.0.0.0:8080" under "http:" in the mounted config, and
# set "token_env" so the webhook needs an X-Squawk-Token (see config.example.yml).
EXPOSE 8080

# Probes 127.0.0.1:8080, which answers for both bind choices. Change it if you change the port.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/healthz', timeout=3)"]

CMD ["frigate-squawk"]
