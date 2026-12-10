#!/bin/bash
# Prepare a Tencent Cloud Marketplace image builder: Ubuntu 24.04 + Docker + Octop Bot.
#
# Runs as root on a fresh builder (build_image.py sends it over TAT). Installs security
# updates and Docker, pulls the Bot web image, installs the octop-bot service, helper and
# login banner, smoke-tests one start, and leaves no instance data, password or log behind.
#
#   OCTOP_BOT_VERSION=1.0.9 bash setup.sh
set -euo pipefail

BOT_VERSION="${OCTOP_BOT_VERSION:?set OCTOP_BOT_VERSION, e.g. 1.0.9}"
BOT_IMAGE="${OCTOP_BOT_IMAGE:-ghcr.io/alison-xx/octop-bot:nas-${BOT_VERSION}}"
export DEBIAN_FRONTEND=noninteractive
APT_OPTS=(-y -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold)

step() { echo "==> $(date +%H:%M:%S) $*"; }

step "security updates"
apt-get update
apt-get "${APT_OPTS[@]}" full-upgrade
apt-get "${APT_OPTS[@]}" install ca-certificates curl jq
apt-get -y autoremove --purge

step "docker (Tencent Cloud mirror)"
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://mirrors.cloud.tencent.com/docker-ce/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
codename="$(. /etc/os-release && echo "${VERSION_CODENAME}")"
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://mirrors.cloud.tencent.com/docker-ce/linux/ubuntu ${codename} stable" \
    > /etc/apt/sources.list.d/docker.list
apt-get update
apt-get "${APT_OPTS[@]}" install docker-ce docker-ce-cli containerd.io docker-compose-plugin
mkdir -p /etc/docker
cat > /etc/docker/daemon.json <<'EOF'
{
  "registry-mirrors": ["https://mirror.ccs.tencentyun.com"],
  "log-driver": "json-file",
  "log-opts": {"max-size": "20m", "max-file": "3"}
}
EOF
systemctl enable docker containerd
systemctl restart docker

install -d -m 0755 /usr/local/lib/octop-bot
# From mainland CVMs ghcr.io answers, but its blob CDN stalls or resets image downloads
# (a 1.0.9 build got 11 MB in 20 minutes). So each release's image is also published as a
# `docker save` archive on dl.lynxce.cn (publish_archive.sh), which is tried first and
# checked against its .sha256. ghcr.io and the NJU mirror stay as fallbacks. With DIGEST
# (the linux/amd64 manifest digest, resolved on the build machine) the result must be that image.
cat > /usr/local/lib/octop-bot/pull <<'EOF'
#!/bin/bash
# pull IMAGE [DIGEST]: fetch ghcr.io/alison-xx/octop-bot:nas-<version>.
set -uo pipefail
image="$1" digest="${2:-}"
path="${image#ghcr.io/}"
repo="${path%%:*}"
version="${image##*:nas-}"
url="https://dl.lynxce.cn/releases/octop-bot/docker/octop-bot-nas-${version}-$(dpkg --print-architecture).tar"
matches() { [ -z "$digest" ] || [ "$(docker image inspect -f '{{.Id}}' "$image" 2>/dev/null)" = "$digest" ]; }

tmp="$(mktemp -d /var/tmp/octop-bot-pull.XXXXXX)"
trap 'rm -rf "$tmp"' EXIT
echo "downloading $url"
if curl -fsS --max-time 30 -o "$tmp/sum" "$url.sha256" &&
    curl -fsSL --retry 5 --retry-all-errors --max-time 3600 -o "$tmp/image.tar" "$url" &&
    [ "$(sha256sum < "$tmp/image.tar" | cut -d' ' -f1)" = "$(cut -d' ' -f1 "$tmp/sum")" ] &&
    docker load -q -i "$tmp/image.tar" && matches; then
    exit 0
fi
rm -f "$tmp/image.tar"

for host in ghcr.io ghcr.io ghcr.io ghcr.nju.edu.cn; do
    if [ -n "$digest" ]; then ref="$host/$repo@$digest"; else ref="$host/$path"; fi
    echo "pulling $ref"
    if timeout 900 docker pull -q "$ref"; then
        [ "$ref" = "$image" ] || docker tag "$ref" "$image"
        [ "$host" = ghcr.io ] || docker rmi "$ref" >/dev/null 2>&1 || true
        exit 0
    fi
    sleep 5
done
echo "could not pull $image" >&2
exit 1
EOF
chmod 0755 /usr/local/lib/octop-bot/pull

step "pull ${BOT_IMAGE}"
/usr/local/lib/octop-bot/pull "${BOT_IMAGE}" "${OCTOP_BOT_IMAGE_DIGEST:-}"

step "install /opt/octop-bot"
install -d -m 0755 /opt/octop-bot /usr/local/lib/octop-bot
install -d -m 0700 /opt/octop-bot/data
cat > /opt/octop-bot/compose.yaml <<'EOF'
# Octop Bot (Tencent Cloud Marketplace image). Manage it with the `octop-bot` command.
name: octop-bot
services:
  bot:
    image: ${OCTOP_BOT_IMAGE}
    container_name: octop-bot
    restart: unless-stopped
    environment:
      # The first start creates a local owner with this per-instance random password.
      # The first Lynxce sign-in must give it once; after that only that Lynxce account
      # can sign in. See `octop-bot info`.
      OCTOP_ADMIN_USERNAME: local
      OCTOP_DEFAULT_PASSWORD: ${OCTOP_BOT_BIND_PASSWORD}
      OCTOP_DEFAULT_TIMEZONE: Asia/Shanghai
    ports:
      - "${OCTOP_BOT_PORT:-80}:8088"
    volumes:
      - /opt/octop-bot/data:/data
EOF
printf 'OCTOP_BOT_IMAGE=%s\nOCTOP_BOT_VERSION=%s\nOCTOP_BOT_PORT=80\n' "${BOT_IMAGE}" "${BOT_VERSION}" \
    > /opt/octop-bot/image.env

cat > /usr/local/lib/octop-bot/firstboot <<'EOF'
#!/bin/bash
# Give this instance its own bind password before Octop Bot first starts.
set -euo pipefail
umask 077
env_file=/opt/octop-bot/.env
if [ ! -s "$env_file" ] || ! grep -q '^OCTOP_BOT_BIND_PASSWORD=' "$env_file"; then
    while :; do
        pw="$(tr -dc 'A-HJ-NP-Za-km-z2-9' </dev/urandom | head -c 16 || true)"
        [[ "$pw" =~ [A-Za-z] && "$pw" =~ [0-9] && ${#pw} -eq 16 ]] && break
    done
    cat /opt/octop-bot/image.env > "$env_file"
    echo "OCTOP_BOT_BIND_PASSWORD=$pw" >> "$env_file"
    printf '%s\n' "$pw" > /root/octop-bot-password.txt
fi
# Keep the image settings current after `octop-bot upgrade` rewrote image.env.
tmp="$(mktemp)"
grep -v -E '^(OCTOP_BOT_IMAGE|OCTOP_BOT_VERSION|OCTOP_BOT_PORT)=' "$env_file" > "$tmp" || true
cat /opt/octop-bot/image.env "$tmp" > "$env_file"
rm -f "$tmp"
chmod 600 "$env_file"
EOF
chmod 0755 /usr/local/lib/octop-bot/firstboot

cat > /etc/systemd/system/octop-bot.service <<'EOF'
[Unit]
Description=Octop Bot
After=docker.service network-online.target
Wants=network-online.target
Requires=docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=/opt/octop-bot
ExecStartPre=/usr/local/lib/octop-bot/firstboot
ExecStart=/usr/bin/docker compose --env-file /opt/octop-bot/.env -f /opt/octop-bot/compose.yaml up -d --remove-orphans
ExecStop=/usr/bin/docker compose --env-file /opt/octop-bot/.env -f /opt/octop-bot/compose.yaml stop
TimeoutStartSec=600

[Install]
WantedBy=multi-user.target
EOF

cat > /usr/local/bin/octop-bot <<'EOF'
#!/bin/bash
# Octop Bot helper for the Tencent Cloud Marketplace image.
set -euo pipefail
DIR=/opt/octop-bot
compose() { docker compose --env-file "$DIR/.env" -f "$DIR/compose.yaml" "$@"; }
port() { sed -n 's/^OCTOP_BOT_PORT=//p' "$DIR/image.env"; }
public_ip() {
    curl -fsS --max-time 2 http://metadata.tencentyun.com/latest/meta-data/public-ipv4 2>/dev/null ||
        hostname -I | awk '{print $1}'
}
url() {
    local p; p="$(port)"
    if [ "$p" = 80 ]; then echo "http://$(public_ip)"; else echo "http://$(public_ip):$p"; fi
}
status_json() { curl -fsS --max-time 3 "http://127.0.0.1:$(port)/api/auth/lynxce/status" 2>/dev/null; }

info() {
    local version s
    version="$(sed -n 's/^OCTOP_BOT_VERSION=//p' "$DIR/image.env")"
    echo "Octop Bot ${version}"
    echo "  访问地址: $(url)   （安全组需放通 TCP $(port)）"
    if ! s="$(status_json)"; then
        echo "  状态: 正在启动（首次开机约 1-2 分钟），稍后再运行 octop-bot info"
        return 0
    fi
    if [ "$(jq -r .claimed <<<"$s")" = true ]; then
        echo "  状态: 运行中，已绑定主人灵策账号（只有该账号能登录）"
    else
        echo "  状态: 运行中，尚未绑定主人"
        echo "  首次登录: 用灵策账号登录，页面要求「原来的本地登录密码」时填写:"
        echo "      $(cat /root/octop-bot-password.txt 2>/dev/null || echo '（见 /root/octop-bot-password.txt）')"
        echo "  第一个完成登录的灵策账号会成为这台 Octop Bot 的主人，请尽快完成。"
    fi
}

latest_version() {
    curl -fsS --max-time 10 https://api.github.com/repos/alison-xx/octop-bot/releases/latest |
        jq -r .tag_name | sed 's/^octop-bot-v//'
}

case "${1:-info}" in
    info) info ;;
    password) cat /root/octop-bot-password.txt ;;
    status) compose ps ;;
    logs) shift; compose logs --tail=200 "$@" ;;
    restart) compose restart ;;
    stop) compose stop ;;
    start) systemctl start octop-bot && compose up -d ;;
    upgrade)
        version="${2:-$(latest_version)}"
        [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+([-.][0-9A-Za-z.]+)?$ ]] || { echo "版本号无效: $version" >&2; exit 1; }
        image="ghcr.io/alison-xx/octop-bot:nas-${version}"
        echo "升级到 ${version}（${image}），数据保留在 $DIR/data"
        /usr/local/lib/octop-bot/pull "$image"
        backup="$DIR/backup-$(date +%Y%m%d-%H%M%S).tar.gz"
        compose stop
        tar -C "$DIR" -czf "$backup" data
        echo "已备份数据到 $backup"
        sed -i -e "s#^OCTOP_BOT_IMAGE=.*#OCTOP_BOT_IMAGE=${image}#" \
            -e "s#^OCTOP_BOT_VERSION=.*#OCTOP_BOT_VERSION=${version}#" "$DIR/image.env"
        /usr/local/lib/octop-bot/firstboot
        compose up -d
        echo "完成。运行 octop-bot info 查看状态。"
        ;;
    backup)
        backup="$DIR/backup-$(date +%Y%m%d-%H%M%S).tar.gz"
        compose stop
        tar -C "$DIR" -czf "$backup" data
        compose up -d
        echo "已备份到 $backup"
        ;;
    *)
        cat <<USAGE
用法: octop-bot [命令]
  info       访问地址、运行状态、首次登录密码（默认）
  password   显示首次绑定密码
  status     容器状态
  logs       最近日志（可加 -f 持续查看）
  restart    重启服务
  stop/start 停止 / 启动
  upgrade [版本]  升级到指定版本（默认最新正式版），升级前自动备份数据
  backup     备份数据目录
USAGE
        ;;
esac
EOF
chmod 0755 /usr/local/bin/octop-bot

cat > /etc/update-motd.d/99-octop-bot <<'EOF'
#!/bin/sh
echo
/usr/local/bin/octop-bot info 2>/dev/null || true
echo "  管理命令: octop-bot help"
echo
EOF
chmod 0755 /etc/update-motd.d/99-octop-bot

systemctl daemon-reload
systemctl enable octop-bot.service

step "smoke test"
systemctl start octop-bot.service
ok=""
for _ in $(seq 1 90); do
    if s="$(curl -fsS --max-time 3 http://127.0.0.1/api/auth/lynxce/status)"; then ok="$s"; break; fi
    sleep 4
done
echo "status: ${ok:-<none>}"
docker logs --tail 30 octop-bot || true
[ -n "$ok" ] || { echo "Octop Bot did not answer" >&2; exit 1; }
[ "$(jq -r .enabled <<<"$ok")" = true ] || { echo "Lynxce sign-in is not enabled" >&2; exit 1; }
[ "$(jq -r .legacy_owner <<<"$ok")" = true ] || { echo "bind password owner was not created" >&2; exit 1; }
curl -fsS --max-time 5 -o /dev/null http://127.0.0.1/ || { echo "dashboard not served" >&2; exit 1; }
/usr/local/bin/octop-bot info

step "clean instance data"
systemctl stop octop-bot.service
docker compose --env-file /opt/octop-bot/.env -f /opt/octop-bot/compose.yaml down --remove-orphans
docker image prune -f
find /opt/octop-bot/data -mindepth 1 -delete
rm -f /opt/octop-bot/.env /root/octop-bot-password.txt /opt/octop-bot/backup-*.tar.gz

if [ "${OCTOP_BOT_KEEP_LOGS:-0}" != 1 ]; then
    step "clean logs and history"
    apt-get clean
    rm -rf /var/lib/apt/lists/*
    journalctl --rotate || true
    journalctl --vacuum-time=1s || true
    find /var/log -type f \( -name '*.gz' -o -name '*.[0-9]' -o -name '*.old' \) -delete
    find /var/log -type f -exec truncate -s 0 {} +
    rm -rf /tmp/* /var/tmp/* /root/.cache /root/.docker
    rm -f /root/.bash_history /home/*/.bash_history /root/.lesshst /root/.viminfo
fi
# Every instance made from the image gets its own machine-id on first boot.
truncate -s 0 /etc/machine-id
rm -f /var/lib/dbus/machine-id
ln -s /etc/machine-id /var/lib/dbus/machine-id
step "done"
