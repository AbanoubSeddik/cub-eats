# Builds the three frontends and bakes them into a Caddy image.
# Build context: the repository root (see docker-compose.prod.yml); the
# ignore list is Dockerfile.dockerignore next to this file.
FROM node:24-bookworm-slim AS build
ARG API_BASE_URL
ARG WS_BASE_URL
ENV VITE_API_BASE_URL=${API_BASE_URL} VITE_WS_BASE_URL=${WS_BASE_URL}
WORKDIR /src
COPY frontend/ .
# --ignore-scripts: no package install hook gets to run code in the build.
RUN set -e; for app in student-app restaurant-dashboard driver-app; do \
      cd /src/$app && npm ci --ignore-scripts --no-audit --no-fund && npm run build; \
    done

FROM caddy:2-alpine
COPY --from=build /src/student-app/dist /srv/student
COPY --from=build /src/restaurant-dashboard/dist /srv/dashboard
COPY --from=build /src/driver-app/dist /srv/driver
COPY deploy/caddy/Caddyfile /etc/caddy/Caddyfile
