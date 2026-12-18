FROM node:22-alpine AS build

RUN corepack enable
WORKDIR /app

COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile

COPY frontend/ ./
# Compose passes the values of the root .env as one argument. The file itself
# never enters a build context, and a change to it still rebuilds this step.
ARG UI_ENV
RUN printf '%s\n' "$UI_ENV" > .env && pnpm exec nuxt generate --dotenv .env && rm -f .env

FROM nginx:1.27-alpine

COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/.output/public /usr/share/nginx/html

EXPOSE 80

# Development stage used by docker-compose.dev.yml: Nuxt serves the app and
# watches the bind-mounted frontend source for live changes.
FROM node:22-alpine AS dev

RUN corepack enable
WORKDIR /app

EXPOSE 3000

CMD ["sh", "-c", "CI=true pnpm install --frozen-lockfile --store-dir /pnpm/store && exec pnpm exec nuxt dev --dotenv /.env --host 0.0.0.0 --port 3000"]
