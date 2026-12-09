#!/bin/bash
# xdgdata.sh: the box's shared XDG_DATA_HOME / XDG_STATE_HOME / XDG_CACHE_HOME (type, mtime, size, path of every entry),
# files per dir (G)
for d in /root/pcbr/xdg/data /root/pcbr/xdg/state /root/pcbr/xdg/cache; do
  echo "== $d: $(find $d -type f | wc -l) files, $(find $d -mindepth 1 -type d | wc -l) dirs"
  find $d -mindepth 1 -printf '%y %TY-%Tm-%Td %TH:%TM %s %p\n'
done
