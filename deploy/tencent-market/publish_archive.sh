#!/bin/bash
# Publish the Bot web image of one release as a `docker save` archive on dl.lynxce.cn:
#
#   deploy/tencent-market/publish_archive.sh 1.0.9
#
# Marketplace builders and bought instances (`octop-bot upgrade`) download it from
#   https://dl.lynxce.cn/releases/octop-bot/docker/octop-bot-nas-<version>-amd64.tar(.sha256)
# because ghcr.io downloads stall on mainland servers. Runs on a Mac with Docker (containerd
# image store) and SSH to the production host.
set -euo pipefail
version="${1:?usage: publish_archive.sh <version>}"
host="${OCTOP_PROD_HOST:-root@112.124.97.10}"
image="ghcr.io/alison-xx/octop-bot:nas-${version}"
name="octop-bot-nas-${version}-amd64.tar"
key="releases/octop-bot/docker/${name}"
url="https://dl.lynxce.cn/${key}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

digest="$(python3 - "$version" <<'PY'
import json, sys, urllib.request
repo = "alison-xx/octop-bot"
with urllib.request.urlopen(f"https://ghcr.io/token?scope=repository:{repo}:pull", timeout=20) as r:
    token = json.load(r)["token"]
req = urllib.request.Request(
    f"https://ghcr.io/v2/{repo}/manifests/nas-{sys.argv[1]}",
    headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.oci.image.index.v1+json"},
)
with urllib.request.urlopen(req, timeout=20) as r:
    index = json.load(r)
print(next(m["digest"] for m in index["manifests"] if m.get("platform") == {"architecture": "amd64", "os": "linux"}))
PY
)"
echo "$image linux/amd64 = $digest"
docker pull -q --platform linux/amd64 "$image"
docker save --platform linux/amd64 -o "$work/$name" "$image"
# A loaded image keeps the saved manifest digest as its ID; the builder checks it.
tar -xOf "$work/$name" index.json | python3 -c '
import json, sys
got = json.load(sys.stdin)["manifests"][0]["digest"]
sys.exit(0 if got == sys.argv[1] else f"archive holds {got}, expected {sys.argv[1]}")' "$digest"
(cd "$work" && shasum -a 256 "$name" > "$name.sha256")
ls -l "$work"

cat > "$work/upload.py" <<'PY'
import os
import sys

import boto3
from botocore.config import Config
from octop.infra.cloud.bot_cloud.files import FileStoreConfig

key = sys.argv[1]
cfg = FileStoreConfig.from_env()
s3 = boto3.client(
    "s3",
    aws_access_key_id=cfg.access_key_id,
    aws_secret_access_key=cfg.secret_access_key,
    endpoint_url=cfg.server_endpoint_url,
    region_name=cfg.region,
    config=Config(
        s3={"addressing_style": cfg.addressing},
        retries={"max_attempts": 8},
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
    ),
)
name = os.path.basename(key)
# The archive first: clients read the .sha256 first and then expect the archive to be there.
for suffix, kind in (("", "application/x-tar"), (".sha256", "text/plain")):
    s3.upload_file(f"/in/{name}{suffix}", cfg.bucket, key + suffix, ExtraArgs={"ContentType": kind})
    print("uploaded", key + suffix, flush=True)
PY

# Upload from the production host with the active cloud slot's OSS settings, as the manifest
# sync does. A Mac uploads to it at a few hundred KB/s: 745 MB took about 40 minutes.
remote="/tmp/octop-market-${version}"
ssh "$host" "mkdir -p $remote"
scp -q "$work/$name" "$work/$name.sha256" "$work/upload.py" "$host:$remote/"
ssh "$host" "set -e; slot=\$(cat /var/lib/octop-production-release/route);
    image=\$(docker inspect -f '{{.Image}}' octop-slot-\$slot);
    docker run --rm --memory 512m --env-file /opt/octop-bot-cloud/octop.env -v $remote:/in:ro \
        --entrypoint /app/.venv/bin/python \$image /in/upload.py $key;
    rm -rf $remote" </dev/null

want="$(cut -d' ' -f1 "$work/$name.sha256")"
got="$(curl -fsSL "$url" | shasum -a 256 | cut -d' ' -f1)"
[ "$got" = "$want" ] || { echo "dl.lynxce.cn serves sha256 $got, expected $want" >&2; exit 1; }
echo "published $url"
