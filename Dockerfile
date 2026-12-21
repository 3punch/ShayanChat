FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src ./src
COPY bot.py .

RUN mkdir -p .state
VOLUME ["/app/.state"]

CMD ["python", "bot.py"]
