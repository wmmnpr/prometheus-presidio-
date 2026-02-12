FROM python:3.12-slim

WORKDIR /app

# Install system deps required by Presidio's spaCy NLP model
RUN apt-get update && \
    apt-get install -y --no-install-recommends gcc g++ && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Download the default spaCy English model used by Presidio
RUN python -m spacy download en_core_web_lg

COPY scanner.py .

ENTRYPOINT ["python", "scanner.py"]
