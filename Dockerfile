FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bulk_import.py exhibitions_bulk.json ./
COPY exhibitions_finder/ exhibitions_finder/

ENV HOST=0.0.0.0 PORT=5000 PYTHONUNBUFFERED=1
USER nobody
EXPOSE 5000

CMD ["python", "exhibitions_finder/app.py"]
