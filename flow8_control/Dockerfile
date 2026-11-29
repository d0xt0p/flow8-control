FROM python:3.13-alpine
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend ./backend
COPY web ./web
RUN python -m compileall -q backend
CMD ["python", "-m", "backend.app", "--host", "0.0.0.0", "--port", "8099", "--options", "/data/options.json", "--data-dir", "/data"]

