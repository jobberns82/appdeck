FROM python:3.13-alpine
ARG VERSION=onbekend
LABEL org.opencontainers.image.version=$VERSION \
      org.opencontainers.image.source=https://github.com/jobberns82/appdeck
RUN pip install --no-cache-dir PyYAML==6.0.3
WORKDIR /srv
COPY VERSIE ./
COPY app ./app
COPY public ./public
ENV PORT=5750 DATA_DIR=/data PYTHONUNBUFFERED=1
EXPOSE 5750
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD wget -qO- http://127.0.0.1:5750/api/versie >/dev/null || exit 1
CMD ["python", "app/server.py"]
