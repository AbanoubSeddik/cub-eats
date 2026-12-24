# Production image for the Django backend (Daphne ASGI server + sweeper).
# Built by deploy/docker-compose.prod.yml; see deploy/README.md.
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Hash-pinned install: a tampered or swapped package fails the build.
COPY requirements.lock ./
RUN pip install --require-hashes -r requirements.lock

# Unprivileged runtime user; it owns only the upload directories.
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app \
 && mkdir -p /app/media /app/private_media /app/staticfiles \
 && chown app:app /app/media /app/private_media /app/staticfiles

COPY --chown=root:root . .

# Admin CSS/JS is collected at deploy time by the `migrate` service into a
# volume Caddy serves (an image-baked copy would go stale in the volume).

USER app
EXPOSE 8000

# Bound inside the container only; the port is not published to the host
# (Caddy reaches it over the private compose network).
CMD ["daphne", "--bind", "0.0.0.0", "--port", "8000", "config.asgi:application"]
