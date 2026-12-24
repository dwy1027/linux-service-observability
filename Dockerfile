FROM python:3.12-slim
WORKDIR /app
COPY linux_observer linux_observer
COPY examples examples
RUN mkdir -p /data && chown 10001:10001 /data
USER 10001:10001
EXPOSE 8080
CMD ["python", "-m", "linux_observer.server", "--config", "examples/container-config.json", "--database", "/data/incidents.db", "--host", "0.0.0.0"]
