FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-fra fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
ARG REQS=requirements.txt
COPY requirements.txt requirements-full.txt ./
RUN pip install --no-cache-dir -r ${REQS}
COPY . .
RUN useradd -m assurdoc && chown -R assurdoc /app
USER assurdoc
EXPOSE 8000 8501
CMD ["uvicorn", "assurdoc.api:app", "--host", "0.0.0.0", "--port", "8000"]
