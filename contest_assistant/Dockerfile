ARG BUILD_FROM
FROM $BUILD_FROM

# su-exec: drop root before the app starts (see run.sh)
RUN apk add --no-cache python3 py3-pip su-exec \
 && adduser -D -H -s /sbin/nologin app

COPY app/requirements.txt /app/requirements.txt
RUN pip3 install --no-cache-dir --break-system-packages --require-hashes -r /app/requirements.txt

COPY app /app
COPY run.sh /run.sh
RUN chmod 0755 /run.sh && chmod -R a+rX,a-w /app
WORKDIR /app

CMD ["/run.sh"]
