# Standard library only, no pip install. Deploy only after the owner approves.
FROM python:3.14-slim
WORKDIR /app
COPY server.py bench_results.json ./
COPY scout ./scout
COPY static ./static
COPY tests ./tests
ENV PYTHONUNBUFFERED=1
EXPOSE 8765
CMD ["python", "server.py", "8765"]
