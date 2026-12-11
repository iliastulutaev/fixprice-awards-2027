FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py .
COPY site ./site
ENV PORT=8000 DATA_DIR=/data
EXPOSE 8000
CMD ["sh", "-c", "gunicorn --workers 2 --threads 8 --bind 0.0.0.0:${PORT} app:application"]
