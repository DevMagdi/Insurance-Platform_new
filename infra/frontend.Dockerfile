# syntax=docker/dockerfile:1
# Build context is the repository root; the SPA talks to the API through the nginx proxy below,
# so no API origin has to be baked into the bundle.
FROM node:22-alpine AS build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM nginx:1.27-alpine AS runtime
# The nginx image renders /etc/nginx/templates/*.template through envsubst at startup, so the API origin is
# a deployment setting instead of a baked-in hostname. The default keeps `docker compose` working untouched.
COPY infra/nginx.conf.template /etc/nginx/templates/default.conf.template
ENV API_UPSTREAM=http://backend:8000
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
