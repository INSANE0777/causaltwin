# AppSail / any container host. Same app, same cache behaviour as local.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    CAUSALTWIN_CACHE=/tmp/causaltwin/startup.pkl \
    PORT=8080

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY core ./core
COPY sim ./sim
COPY design ./design
COPY calib.json .

EXPOSE 8080

# One process: the startup cache is built once and served from memory.
CMD ["sh", "-c", "uvicorn app.api:app --host 0.0.0.0 --port ${PORT}"]
