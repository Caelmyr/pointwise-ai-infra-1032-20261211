FROM python:3.11-slim
WORKDIR /meter
COPY src src
COPY examples examples
COPY tests tests
ENV PYTHONPATH=/meter/src PYTHONDONTWRITEBYTECODE=1
CMD ["python3", "-m", "expertmeter", "--state", "/state", "serve", "--bind", "0.0.0.0"]
