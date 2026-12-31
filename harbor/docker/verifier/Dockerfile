FROM kicad/kicad@sha256:40568bc95527f3a673a31a9b59badf512e71046c2d5068a364503c525f946a4e
USER root
ENV HSBENCH_DEPS=/opt/hsbench/deps KPY=/usr/bin/python3 LC_ALL=C.UTF-8 LANG=C.UTF-8 \
    PYTHONDONTWRITEBYTECODE=1
RUN --mount=type=bind,source=wheels,target=/wheels \
    PYTHONPATH=/wheels/pip-25.3-py3-none-any.whl /usr/bin/python3 -m pip install \
      --no-index --find-links=/wheels --no-cache-dir --no-compile --only-binary=:all: \
      --target /opt/hsbench/deps numpy==2.4.6 shapely==2.1.2 && \
    ln -sf /usr/bin/python3 /usr/local/bin/python

WORKDIR /opt/route-all-pcb/for_score/benchmark_v1.7.6
COPY scorer/ ./
RUN python3 -B -X utf8 generate_linux_lock.py && \
    mkdir -p private plan /logs/verifier && chown kicad plan /logs/verifier
COPY harbor/ /opt/route-all-pcb/harbor/
COPY --chmod=755 harbor/verifier/test.sh /tests/test.sh
ENV HOME=/home/kicad
USER kicad
ENTRYPOINT []
CMD ["/tests/test.sh"]
