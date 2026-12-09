#!/usr/bin/env python3
# r2verify.py (G): on the box, after unpacking: MANIFEST.json's own sha256, then every MANIFEST file's sha256, the two
# kquiet hashes, jobs.jsonl's sha256 and the box jar's sha256 against MANIFEST's jar entry. Read-only.
import hashlib, json, os, sys
root = sys.argv[1]
h = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()  # noqa: E731
mp = os.path.join(root, "MANIFEST.json")
print("MANIFEST.json", h(mp), "want db89d628f2c963ad20bbedb301cb8a6a0a1fded965410904e36fd2089b9b819f")
man = json.load(open(mp))
ok, bad, miss = 0, [], []
for e in man["files"]:
    p = os.path.join(root, e["path"])
    if not os.path.exists(p):
        miss.append(e["path"])
    elif h(p) != e["sha256"]:
        bad.append(e["path"])
    else:
        ok += 1
print("MANIFEST files: %d listed, %d ok, %d bad %s, %d missing %s" % (len(man["files"]), ok, len(bad), bad[:5], len(miss), miss[:5]))
for k in ("harness/kquiet.py", "tools/kquiet.py"):
    print(k, h(os.path.join(root, k)), "want fd538ebbd971dc88938b82e82a08d1365be0ffa5482286cf98d2429b6f2882e1")
print("jobs.jsonl", h(os.path.join(root, "jobs.jsonl")), "want 0fb7af40d65de75c8c86ab1a9f196eb9898e71fa2b8d45dc1ecbc79f28f22a0a",
      "lines", sum(1 for _ in open(os.path.join(root, "jobs.jsonl"))))
print("upload_list.tsv", h(os.path.join(root, "upload_list.tsv")), "want 491be9cc2decfe09172ba3b79e9b8f78fdb40fbf8e269699a86356fcc0d4420b")
jar = "/root/pcbr/data/dl/freerouting/freerouting-2.5.0.jar"
print("box jar", h(jar), "MANIFEST jar", man["jar"]["sha256"], "equal", h(jar) == man["jar"]["sha256"])
n = sum(len(fs) for _, _, fs in os.walk(root))
print("files under root", n)
