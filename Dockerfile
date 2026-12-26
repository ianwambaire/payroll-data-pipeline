FROM node:22-bookworm-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN VITE_PUBLIC_DEMO=true npm run build

FROM python:3.14-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY payroll/ ./payroll/
COPY --from=frontend /app/frontend/dist ./frontend/dist
CMD ["python", "-m", "payroll.demo"]
