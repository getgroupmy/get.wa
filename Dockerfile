FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir /data && chown 10001:10001 /data
COPY gateway.py worker.py backup.py VERSION CHANGELOG.md schema.sql phone.html admin.html ./
USER 10001:10001
ENV DB=/data/wa.db PYTHONDONTWRITEBYTECODE=1
CMD ["uvicorn","gateway:app","--host","0.0.0.0","--port","8765"]
