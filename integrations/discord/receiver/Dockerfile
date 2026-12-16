FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=10001:10001 app.py .
COPY --chown=10001:10001 water_ui.py .
COPY discord_ai.py .
COPY --chown=10001:10001 h4_switch_ui.py .
COPY --chown=10001:10001 h4_ui.py .
COPY --chown=10001:10001 h4_dispatch.py .

RUN useradd --create-home --uid 10001 appuser

USER appuser

EXPOSE 8000

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
