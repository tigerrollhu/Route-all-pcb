#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
jar=${FR_JAR:-/mnt/e/codex/benchmark测评/results/benchmark_v17_reconstruction/validation_phase8b2_routers/lib/freerouting-2.6.0.jar}
args=(--platform linux/amd64 --provenance=false)
while (($#)); do
    case "$1" in
        --fr-jar) jar=$2; shift 2 ;;
        --build-arg)
            # Explicit proxy values apply to both the host downloads and Docker build steps.
            name=${2%%=*}
            case "${name^^}" in
                HTTP_PROXY|HTTPS_PROXY|NO_PROXY)
                    if [[ $2 == *=* ]]; then export "${name^^}=${2#*=}" "${name,,}=${2#*=}"; fi ;;
                *) echo "Only proxy build arguments are supported" >&2; exit 2 ;;
            esac
            shift 2 ;;
        *) echo "usage: $0 [--fr-jar PATH] [--build-arg HTTP_PROXY=...] ..." >&2; exit 2 ;;
    esac
done
for name in HTTP_PROXY HTTPS_PROXY NO_PROXY http_proxy https_proxy no_proxy; do
    if [[ -n ${!name:-} ]]; then args+=(--build-arg "$name"); fi
done
# A loopback proxy in WSL is only reachable from host-network build steps.
if [[ ${HTTPS_PROXY:-${https_proxy:-}}${HTTP_PROXY:-${http_proxy:-}} == *://127.0.0.1:* ]]; then
    args+=(--network=host)
fi
check() { printf '%s  %s\n' "$1" "$2" | sha256sum --check --status; }
fr_sha=a2929fe37767a71d119f52ac99a1615a9aa2b0538742fa514ddafd72a7785729
check "$fr_sha" "$jar" || { echo "Missing or incorrect Freerouting JAR: $jar" >&2; exit 1; }

cache=harbor/.runs/downloads
mkdir -p "$cache"
stage=$(mktemp -d harbor/.runs/build.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
fetch() {
    local file="$cache/${2##*/}"
    if ! [[ -f $file ]] || ! check "$1" "$file"; then
        curl --fail --location --retry 3 --silent --show-error "$2" -o "$stage/download"
        check "$1" "$stage/download" || { echo "Bad SHA-256: $file" >&2; exit 1; }
        mv "$stage/download" "$file"
    fi
    cp "$file" "$3"
}
# Separate, explicit allowlists. No checkout, catalog, private key or score code in the agent context.
v=$stage/verifier
a=$stage/agent
mkdir -p "$v"/{wheels,scorer/vendor,harbor/verifier} "$a"/{tools,pi_extension}
pypi=https://files.pythonhosted.org/packages
fetch 9655943313a94722b7774661c21049070f6bbb0a1516bf02f7c8d5d9201514cd \
    "$pypi/44/3c/d717024885424591d5376220b5e836c2d5293ce2011523c9de23ff7bf068/pip-25.3-py3-none-any.whl" "$v/wheels/"
fetch a7830bab239b79cda9c08c2da014761cafb48da6150e1da17ac06283f43b6089 \
    "$pypi/a5/9d/3584b9984ca4c047aea75214ce1a4c4c73d849bd71b604264b7f5653f8a8/numpy-2.4.6-cp313-cp313-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl" "$v/wheels/"
fetch 7ed1a5bbfb386ee8332713bf7508bc24e32d24b74fc9a7b9f8529a55db9f4ee6 \
    "$pypi/f2/a2/83fc37e2a58090e3d2ff79175a95493c664bcd0b653dd75cb9134645a4e5/shapely-2.1.2-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.whl" "$v/wheels/"
cp -r "$v/wheels" "$a/"
fetch 9aa8e9d2298ab68c600bd6fb86a6c13bce11a4eca1ba9b39d79fa021755d7c37 \
    https://nodejs.org/dist/v22.22.0/node-v22.22.0-linux-x64.tar.xz "$a/node.tar.xz"
cp "$jar" "$a/freerouting-2.6.0.jar"
cp harbor/tools/{pcb_drc,pcb_freerouting,pcb_time,gateway_bridge}.py "$a/tools/"
cp harbor/pi_extension/{submit_pcb.ts,client.mjs,submit-pcb} "$a/pi_extension/"
s=for_score/benchmark_v1.7.6
cp "$s"/*.py "$s"/{config,engine_locks,environment_lock}.json "$v/scorer/"
cp "$s"/vendor/*.py "$v/scorer/vendor/"
cp harbor/verifier/{verifier_entry.py,test.sh} "$v/harbor/verifier/"
cp harbor/attempt.py "$v/harbor/"
verifier=pcb-bench-verifier:v1.8
agent=pcb-bench-agent:v1.8
docker build "${args[@]}" -t "$verifier" -f harbor/docker/verifier/Dockerfile "$v"
docker build "${args[@]}" -t "$agent" -f harbor/docker/agent/Dockerfile "$a"
docker image inspect "$verifier" "$agent" | python3 -c '
import json,sys
images = {}
for name, image in zip(sys.argv[1:], json.load(sys.stdin), strict=True):
    images[name] = dict(image_id=image["Id"], manifest_digest=image.get("Descriptor", {}).get("digest"),
                        repo_digests=image["RepoDigests"])
print(json.dumps(images, indent=2))' "$verifier" "$agent" > "$stage/images.json"
mv "$stage/images.json" harbor/docker/images.json
cat harbor/docker/images.json
