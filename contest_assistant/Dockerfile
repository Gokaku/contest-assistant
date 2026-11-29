ARG BUILD_FROM
FROM $BUILD_FROM

RUN apk add --no-cache python3 py3-pip

COPY app/requirements.txt /app/requirements.txt
RUN pip3 install --no-cache-dir --break-system-packages --require-hashes -r /app/requirements.txt

COPY app /app
WORKDIR /app

CMD ["python3", "-u", "/app/main.py"]
