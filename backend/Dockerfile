FROM python:3.11-alpine
ENV PYTHONUNBUFFERED=1
RUN apk add --no-cache gcc mariadb-dev musl-dev
WORKDIR /app
COPY ./requirements-build.lock.txt ./requirements.lock.txt ./
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r ./requirements-build.lock.txt \
    && pip install --no-cache-dir --require-hashes --only-binary=:all: --no-binary=docopt,mysqlclient --no-build-isolation -r ./requirements.lock.txt \
    && addgroup -S app && adduser -S app -G app \
    && mkdir -p /var/lib/app && chown -R app:app /app /var/lib/app
USER app
ENTRYPOINT [ "python" ]
CMD ["manage.py","runserver","0.0.0.0:8000"]