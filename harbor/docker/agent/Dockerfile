FROM kicad/kicad@sha256:40568bc95527f3a673a31a9b59badf512e71046c2d5068a364503c525f946a4e
USER root
ENV HSBENCH_DEPS=/opt/hsbench/deps KPY=/usr/bin/python3 LC_ALL=C.UTF-8 LANG=C.UTF-8 \
    PYTHONDONTWRITEBYTECODE=1
RUN --mount=type=bind,source=wheels,target=/wheels \
    PYTHONPATH=/wheels/pip-25.3-py3-none-any.whl /usr/bin/python3 -m pip install \
      --no-index --find-links=/wheels --no-cache-dir --no-compile --only-binary=:all: \
      --target /opt/hsbench/deps numpy==2.4.6 shapely==2.1.2 && \
    ln -sf /usr/bin/python3 /usr/local/bin/python

# Freerouting 2.6.0 uses class format 69 (Java 25).
RUN echo 'deb https://deb.debian.org/debian trixie main' > /tmp/trixie.list && \
    opts='-o Dir::Etc::sourcelist=/tmp/trixie.list -o Dir::Etc::sourceparts=- -o Acquire::Retries=3' && \
    apt-get $opts update && \
    DEBIAN_FRONTEND=noninteractive apt-get $opts install -y --no-install-recommends \
      openjdk-25-jre-headless=25.0.5+8-1~deb13u1 xz-utils && \
    rm -rf /var/lib/apt/lists/* /tmp/trixie.list
RUN --mount=type=bind,source=node.tar.xz,target=/node.tar.xz \
    echo '9aa8e9d2298ab68c600bd6fb86a6c13bce11a4eca1ba9b39d79fa021755d7c37  /node.tar.xz' | sha256sum -c - && \
    tar -xJf /node.tar.xz --strip-components=1 -C /usr/local && \
    npm install -g --no-fund --no-audit @earendil-works/pi-coding-agent@1.3.0 && \
    npm cache clean --force && test "$(pi --version)" = 1.3.0
COPY freerouting-2.6.0.jar /opt/pcb-tools/
RUN echo 'a2929fe37767a71d119f52ac99a1615a9aa2b0538742fa514ddafd72a7785729  /opt/pcb-tools/freerouting-2.6.0.jar' | sha256sum -c - && \
    useradd --create-home --shell /bin/bash agent && \
    install -d -m 0555 /exam && install -d -o agent -g agent /work
COPY tools/ /opt/pcb-tools/
COPY pi_extension/ /opt/pcb-tools/pi_extensions/
RUN chmod 755 /opt/pcb-tools/*.py /opt/pcb-tools/pi_extensions/submit-pcb && \
    ln -s /opt/pcb-tools/pi_extensions/submit-pcb /usr/local/bin/submit-pcb
ENV HOME=/home/agent PYTHONPATH=/opt/hsbench/deps PATH=/opt/pcb-tools:$PATH
WORKDIR /work
USER agent
ENTRYPOINT []
CMD ["/bin/bash"]
