FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/opt/rdgen RDGEN_DATA_DIR=/data
WORKDIR /opt/rdgen
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && useradd --uid 10001 --create-home rdgen \
 && mkdir /data && chown rdgen:rdgen /data
COPY . .
USER rdgen
WORKDIR /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"
CMD ["sh", "-c", "python /opt/rdgen/manage.py migrate --noinput && exec gunicorn -c /opt/rdgen/gunicorn.conf.py rdgen.wsgi:application"]
