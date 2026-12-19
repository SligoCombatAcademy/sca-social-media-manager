FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN chmod -R a+rX /app && python manage.py collectstatic --noinput && python manage.py check
USER 10001
CMD ["sh","-c","if [ \"$ROLE\" = worker ]; then exec python manage.py worker; else python manage.py migrate --noinput && python manage.py bootstrap_owner && exec gunicorn club.wsgi --bind 0.0.0.0:${PORT:-8000} --workers 2 --threads 4 --timeout 300; fi"]
