FROM node:24-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-fund
COPY web .
RUN npm run build

FROM python:3.11-slim
WORKDIR /app
RUN useradd --create-home clerk && mkdir local && chown clerk local
COPY pyproject.toml ./
COPY src src
RUN pip install --no-cache-dir -e .
COPY data data
COPY evals/cases.json evals/cases.json
COPY --from=web /web/dist web/dist
USER clerk
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s CMD python -c "import urllib.request as u; u.urlopen('http://localhost:8000/health')"
CMD ["uvicorn", "business_agents.api:app", "--host", "0.0.0.0", "--port", "8000"]
