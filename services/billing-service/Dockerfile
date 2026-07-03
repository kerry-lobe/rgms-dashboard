FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE ${PORT:-5000}
HEALTHCHECK --interval=15s --timeout=5s --retries=3 CMD python -c "import httpx; httpx.get(f\"http://localhost:{__import__(\"os\").getenv(\"PORT\",\"5000\")}/health\")"
CMD ["python", "main.py"]
