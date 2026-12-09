#!/bin/bash
# frchk.sh (G): read-only check for Freerouting and a Java runtime on the box; installs nothing
. /root/pcbr/env.sh 2>/dev/null
echo "PCBR_DATA=$PCBR_DATA PCB_JAVA=${PCB_JAVA:-unset} PCB_FREEROUTING_JAR=${PCB_FREEROUTING_JAR:-unset}"
echo "== jars named freerouting* (data dir, /root, /opt, /usr/local, /usr/share)"
find "$PCBR_DATA" /root /opt /usr/local /usr/share -maxdepth 6 -iname '*freerouting*' 2>/dev/null | grep -v '/proc/' | head -n 20
echo "== freerouting binary on PATH"; command -v freerouting || echo none
echo "== java on PATH"; command -v java || echo none
for j in /usr/bin/java /usr/local/bin/java /usr/lib/jvm/*/bin/java /opt/*/bin/java; do [ -x "$j" ] && echo "found $j"; done
ls -d /usr/lib/jvm/* 2>/dev/null
if command -v java >/dev/null; then java -version 2>&1 | head -n 3; fi
echo "== dpkg java / jre packages"; dpkg -l 2>/dev/null | grep -iE 'openjdk|jre|jdk|temurin' | awk '{print $1, $2, $3}' | head -n 10
echo "== install.sh notes on freerouting / java"; grep -niE 'freerout|java|jdk|jre' /root/pcbr/box/install.sh /root/pcbr/code/9c73490-202611151253/box/install.sh 2>/dev/null | head -n 20
