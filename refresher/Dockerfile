FROM docker:cli

RUN apk add --no-cache curl jq bash docker-cli-compose tini ca-certificates python3

COPY refresh.sh refresh-once.sh switch-server.sh panel.py /usr/local/bin/
COPY static/ /usr/local/share/vpn-panel/
RUN chmod +x /usr/local/bin/refresh.sh /usr/local/bin/refresh-once.sh \
    /usr/local/bin/switch-server.sh /usr/local/bin/panel.py

ENTRYPOINT ["/sbin/tini", "--"]
CMD ["/usr/local/bin/refresh.sh"]
