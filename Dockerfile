FROM python:3.11-slim
WORKDIR /journal
ENV PYTHONDONTWRITEBYTECODE=1
COPY . .
ENTRYPOINT ["python3.11", "-B", "-m", "cursorjournal"]
CMD ["run"]
