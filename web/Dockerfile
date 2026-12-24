FROM node:24-alpine AS deps
WORKDIR /srv
COPY package.json package-lock.json ./
RUN npm ci --no-fund --no-audit
FROM deps AS build
COPY . .
RUN npm run build
FROM nginx:alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /srv/dist /usr/share/nginx/html
