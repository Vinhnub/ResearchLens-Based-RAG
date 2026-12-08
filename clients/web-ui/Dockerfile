FROM node:22-alpine AS base
WORKDIR /app
COPY package.json ./
RUN npm install --no-audit --no-fund || true
COPY . .
EXPOSE 3000
CMD ["npm", "run", "dev"]
