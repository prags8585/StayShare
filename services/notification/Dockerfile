FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
# Shared library first: this layer is identical for every service, so Docker builds it once.
COPY shared /opt/shared
RUN pip install /opt/shared
COPY services/notification/requirements.txt /app/requirements.txt
RUN pip install -r /app/requirements.txt
COPY services/notification /app
ENV PORT=8006
EXPOSE 8006
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
