FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Primero solo las dependencias: así Docker reutiliza esta capa si el código cambia.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY api ./api

# Buena práctica de seguridad: no ejecutar como root.
RUN useradd --create-home appuser
USER appuser

EXPOSE 8000
# La plataforma define el puerto en la variable PORT; en local usa 8000.
CMD ["sh", "-c", "uvicorn api.main:app --host 0.0.0.0 --port ${PORT:-8000}"]