FROM python:3.14.10-slim AS base

ENV PYTHONUNBUFFERED=1
ENV PROJECT_DIR=/am-core

WORKDIR $PROJECT_DIR

RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends libpq5 \
    && rm -rf /var/lib/apt/lists/*

CMD ["daphne", "-b", "0.0.0.0", "-p", "8081", "-v", "0", "settings.asgi:application"]

FROM base AS python-dependencies

ENV UV_PROJECT_ENVIRONMENT=/usr/local

COPY --from=ghcr.io/astral-sh/uv:0.9.21 /uv /uvx /usr/local/bin/
COPY pyproject.toml uv.lock ./

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential libpq-dev libjpeg-dev \
    && rm -rf /var/lib/apt/lists/* \
    && uv sync --no-cache --frozen --no-dev --no-install-project --inexact

FROM python-dependencies AS assets

RUN apt-get update \
    && apt-get install -y --no-install-recommends gettext nodejs npm \
    && rm -rf /var/lib/apt/lists/*

COPY . .

RUN npm --prefix frontend ci \
    && npm --prefix frontend run build:static \
    && rm -rf frontend/node_modules \
    && django-admin compilemessages --ignore .venv --ignore node_modules

FROM python-dependencies AS development

ARG GECKODRIVER_VERSION=0.36.0

RUN apt-get update \
    && apt-get install -y firefox-esr wget gettext nodejs npm \
    && rm -rf /var/lib/apt/lists/*

# Download and install geckodriver
RUN set -eux; \
    arch="$(dpkg --print-architecture)"; \
    case "$arch" in \
        amd64) geckodriver_arch="linux64" ;; \
        arm64) geckodriver_arch="linux-aarch64" ;; \
        *) echo "Unsupported architecture: $arch"; exit 1 ;; \
    esac; \
    wget -O /tmp/geckodriver.tar.gz "https://github.com/mozilla/geckodriver/releases/download/v${GECKODRIVER_VERSION}/geckodriver-v${GECKODRIVER_VERSION}-${geckodriver_arch}.tar.gz" \
    && tar -xzf /tmp/geckodriver.tar.gz -C /usr/local/bin/ \
    && chmod +x /usr/local/bin/geckodriver \
    && rm /tmp/geckodriver.tar.gz

RUN uv sync --no-cache --frozen --all-groups --no-install-project --inexact

COPY . .

RUN django-admin compilemessages --ignore .venv --ignore node_modules

FROM base AS runtime

COPY --from=python-dependencies /usr/local/lib/python3.14/site-packages/ /usr/local/lib/python3.14/site-packages/
COPY --from=python-dependencies /usr/local/bin/daphne /usr/local/bin/django-admin /usr/local/bin/

RUN python -m pip check \
    && python -m pip uninstall -y pip \
    && rm -rf /usr/local/lib/python3.14/ensurepip

COPY --from=assets /am-core/ /am-core/
