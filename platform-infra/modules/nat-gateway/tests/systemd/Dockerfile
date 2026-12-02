# Disposable fixture only: no host networking, credentials or published ports.
FROM ubuntu:24.04@sha256:186072bba1b2f436cbb91ef2567abca677337cfc786c86e107d25b7072feef0c
ENV DEBIAN_FRONTEND=noninteractive
# Use APT's signed mirror selection instead of depending on one archive endpoint.
RUN mkdir -p /etc/apt/mirrors \
    && printf 'http://azure.archive.ubuntu.com/ubuntu/\tpriority:1\nhttp://archive.ubuntu.com/ubuntu/\tpriority:2\n' > /etc/apt/mirrors/ubuntu.list \
    && printf 'http://security.ubuntu.com/ubuntu/\tpriority:1\nhttp://azure.archive.ubuntu.com/ubuntu/\tpriority:2\n' > /etc/apt/mirrors/ubuntu-security.list \
    && printf 'Acquire::Retries "0";\nAcquire::http::Timeout "10";\nAPT::Update::Error-Mode "any";\n' > /etc/apt/apt.conf.d/80-fixture-transport \
    && sed -i \
       -e 's|http://archive.ubuntu.com/ubuntu/\{0,1\}|mirror+file:/etc/apt/mirrors/ubuntu.list|g' \
       -e 's|http://security.ubuntu.com/ubuntu/\{0,1\}|mirror+file:/etc/apt/mirrors/ubuntu-security.list|g' \
       /etc/apt/sources.list.d/ubuntu.sources
RUN apt-get update && apt-get install -y --no-install-recommends \
    systemd systemd-sysv dbus iproute2 iptables openssh-server openssh-client \
    sudo fail2ban python3-systemd python3-pytest python3-yaml cloud-init \
    && rm -rf /var/lib/apt/lists/*
ENV container=docker PYTHONDONTWRITEBYTECODE=1
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
