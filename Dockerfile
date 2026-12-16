FROM node:24-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY index.html tsconfig.json vite.config.ts nginx.conf ./
COPY public/ ./public/
COPY src/ ./src/
COPY scripts/map.mjs ./scripts/
COPY map/ ./map/
ARG VITE_API_URL
ENV VITE_API_URL=$VITE_API_URL
RUN npm run build && mv dist/nginx.conf /tmp/default.conf

FROM nginx:1.29-alpine
COPY --from=build /tmp/default.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
RUN nginx -t
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 CMD wget -q --spider http://127.0.0.1/health || exit 1
