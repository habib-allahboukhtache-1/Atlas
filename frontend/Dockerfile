# ATLAS frontend image (Phase 10). Non-root runtime.
#
# Base image note, honestly: node:22-alpine is referenced by TAG here
# because its digest could not be resolved offline on the build machine.
# Pin it by digest (like the worker image in the root Dockerfile) when a
# network-connected build is available.
FROM node:22-alpine AS build

WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# NEXT_PUBLIC_* is inlined at build time - pass the browser-reachable API URL.
ARG NEXT_PUBLIC_API_BASE=http://localhost:8000
ENV NEXT_PUBLIC_API_BASE=${NEXT_PUBLIC_API_BASE}
RUN npm run build

FROM node:22-alpine

WORKDIR /app
ENV NODE_ENV=production
COPY --from=build /app/.next ./.next
COPY --from=build /app/node_modules ./node_modules
COPY --from=build /app/package.json ./package.json

RUN addgroup -S atlas && adduser -S -G atlas atlas && chown -R atlas:atlas /app
USER atlas

EXPOSE 3000
CMD ["npm", "run", "start"]
