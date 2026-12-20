# syntax=docker/dockerfile:1
# Dev-Container des Kit-Repos (Makefile `dev-up`): Python, uv und die Werkzeuge des Gates; die Quellen kommen per
# Bind-Mount, `make dev-up` installiert die Abhängigkeiten aus uv.lock nach .venv/ im Arbeitsbaum. Das Kit ist eine
# Bibliothek — es gibt kein ausgeliefertes Image. Dieselben Versionen wie user-data-service in my-entertainment
# (Python, Werkzeuge); Binärdateien mit Prüfsumme, uv mit Digest.
FROM python:3.15.3-slim-trixie AS dev
# Jede Stufe aus einem fremden Image aktualisiert zuerst alle Systempakete, nicht erst mit dem nächsten Basis-Image.
RUN DEBIAN_FRONTEND=noninteractive apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends curl git \
    && rm -rf /var/lib/apt/lists/*
ARG HADOLINT_VERSION=2.17.0
ARG HADOLINT_SHA256=f6b18723466c74b16396a3d9a7018a7822592978a7246ddb6f4e2de1357706b3
ARG GITLEAKS_VERSION=8.30.1
ARG GITLEAKS_SHA256=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN curl -fsSL -o /usr/local/bin/hadolint \
        "https://github.com/hadolint/hadolint/releases/download/v${HADOLINT_VERSION}/hadolint-linux-x86_64" \
    && echo "${HADOLINT_SHA256}  /usr/local/bin/hadolint" | sha256sum -c - \
    && chmod 755 /usr/local/bin/hadolint \
    && curl -fsSL -o /tmp/gitleaks.tar.gz \
        "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz" \
    && echo "${GITLEAKS_SHA256}  /tmp/gitleaks.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/gitleaks.tar.gz -C /usr/local/bin gitleaks \
    && rm /tmp/gitleaks.tar.gz
COPY --from=ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af /uv /usr/local/bin/uv
# uvs Cache liegt in einem benannten Volume hier; das Python des Images, nie ein heruntergeladenes. Kopieren statt
# Hardlinks: Cache (Volume) und .venv/ (Bind-Mount) liegen auf verschiedenen Dateisystemen.
RUN mkdir -p /uv-cache && chmod 1777 /uv-cache
ENV UV_CACHE_DIR=/uv-cache UV_PYTHON_DOWNLOADS=never UV_PYTHON=/usr/local/bin/python3 UV_LINK_MODE=copy \
    PYTHONDONTWRITEBYTECODE=1 PATH=/app/.venv/bin:$PATH
WORKDIR /app
# Ohne Angabe nie als root; `make dev-up` startet mit dem Benutzer des Hosts.
USER 65534:65534
