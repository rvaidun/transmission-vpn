FROM docker:cli

RUN apk add --no-cache curl jq bash docker-cli-compose tini ca-certificates

COPY refresh.sh /usr/local/bin/refresh.sh
COPY refresh-once.sh /usr/local/bin/refresh-once.sh
RUN chmod +x /usr/local/bin/refresh.sh /usr/local/bin/refresh-once.sh

ENTRYPOINT ["/sbin/tini", "--"]
CMD ["/usr/local/bin/refresh.sh"]
