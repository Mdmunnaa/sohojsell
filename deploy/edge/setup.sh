#!/usr/bin/env bash
# deploy/edge/setup.sh -- SellPunch: সেলারদের নিজের ডোমেইনের সার্ভার (AWS Lightsail, Ubuntu 24.04 বা Debian 12)।
# বিস্তারিত: deploy/edge/README.md
#
# দুইভাবে চালানো যায়:
#   ১) Lightsail-এ নতুন instance বানানোর সময় "Add launch script" ঘরে পুরো ফাইলটা পেস্ট (প্রথম চালুতে নিজে চলে)।
#   ২) পরে browser SSH-এ:  sudo bash setup.sh   (আবার চালালেও ক্ষতি নেই -- আগের চাবি রেখে শুধু হালনাগাদ করে)
#
# 🔴 স্ক্রিনে যা দেখায় তা ইংরেজিতে: Lightsail-এর browser terminal বাংলা অক্ষর দেখাতে পারে না। মন্তব্য বাংলায় থাকুক।
# shellcheck disable=SC1090  # /etc/caddy/sellpunch-edge.env -- নিচে বানানো হয়
set -euo pipefail

# ---------------------------------------------------------------- এখানে বদলাতে পারেন
# গোপন চাবি -- Cloudflare Worker "sellpunch" → Settings → Variables and Secrets → DOMAIN_PROXY_SECRET-এর সাথে হুবহু এক।
# খালি রাখলে সার্ভার নিজে একটা বানায়; পরে দেখতে:  sudo sellpunch-edge key
SP_PROXY_KEY="${SP_PROXY_KEY:-}"
SP_APP_HOST="${SP_APP_HOST:-sellpunch.com}"
SP_EDGE_HOST="${SP_EDGE_HOST:-shops.sellpunch.com}"
SP_ACME_EMAIL="${SP_ACME_EMAIL:-admin@sellpunch.com}"
# ----------------------------------------------------------------

ENV_FILE=/etc/caddy/sellpunch-edge.env
DROPIN=/etc/systemd/system/caddy.service.d/sellpunch-edge.conf

say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
ok()   { printf '\033[1;32mOK  %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31mERROR %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "Run it as root: sudo bash $0"
command -v apt-get >/dev/null || die "This script needs Ubuntu or Debian"
export DEBIAN_FRONTEND=noninteractive
# নতুন সার্ভার চালুর প্রথম কয়েক মিনিট Ubuntu নিজে আপডেট বসায় -- তখন অপেক্ষা (১০ মিনিট পর্যন্ত), ভেঙে পড়ে না
apt_get() { apt-get -o DPkg::Lock::Timeout=600 "$@"; }

# সবচেয়ে ছোট প্ল্যানে (512 MB) apt চালানোর সময় মেমরি ফুরিয়ে না যায়
if [ -z "$(swapon --show --noheadings 2>/dev/null)" ]; then
    say "Adding 1 GB swap"
    if fallocate -l 1G /swapfile 2>/dev/null || dd if=/dev/zero of=/swapfile bs=1M count=1024 status=none; then
        chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
        grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
    fi
fi

say "Installing Caddy (official package)"
apt_get update -q
apt_get install -y -q debian-keyring debian-archive-keyring apt-transport-https curl gnupg unattended-upgrades openssl
if [ ! -s /usr/share/keyrings/caddy-stable-archive-keyring.gpg ]; then
    curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/gpg.key \
        | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
    chmod o+r /usr/share/keyrings/caddy-stable-archive-keyring.gpg
fi
curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt > /etc/apt/sources.list.d/caddy-stable.list
chmod o+r /etc/apt/sources.list.d/caddy-stable.list
apt_get update -q
apt_get install -y -q caddy
# নিরাপত্তার আপডেট নিজে থেকে (Caddy-ও এই repo থেকে নতুন সংস্করণ পায়)
dpkg-reconfigure -f noninteractive unattended-upgrades >/dev/null 2>&1 || true
ok "Caddy $(caddy version | cut -d' ' -f1)"

say "Saving settings to $ENV_FILE"
if [ -z "$SP_PROXY_KEY" ] && [ -s "$ENV_FILE" ]; then
    # আবার চালালে আগের চাবিই থাকে (Worker-এর Secret বদলাতে হয় না)
    SP_PROXY_KEY=$(sed -n 's/^SP_PROXY_KEY=//p' "$ENV_FILE")
fi
if [ -z "$SP_PROXY_KEY" ]; then
    SP_PROXY_KEY=$(openssl rand -hex 32)
    NEW_KEY=1
fi
[[ $SP_PROXY_KEY =~ ^[A-Za-z0-9_-]{32,128}$ ]] \
    || die "SP_PROXY_KEY must be 32-128 letters/digits (no spaces or symbols)"
install -d -m 755 /etc/caddy
umask 027
cat > "$ENV_FILE" <<ENVFILE
SP_PROXY_KEY=$SP_PROXY_KEY
SP_APP_HOST=$SP_APP_HOST
SP_EDGE_HOST=$SP_EDGE_HOST
SP_ACME_EMAIL=$SP_ACME_EMAIL
ENVFILE
umask 022
chown root:caddy "$ENV_FILE"
chmod 640 "$ENV_FILE"

install -d -m 755 "$(dirname "$DROPIN")"
printf '# Installed by SellPunch deploy/edge/setup.sh\n[Service]\nEnvironmentFile=%s\n' "$ENV_FILE" > "$DROPIN"
systemctl daemon-reload

say "Writing /etc/caddy/Caddyfile"
cat > /etc/caddy/Caddyfile.new <<'CADDYFILE'
# /etc/caddy/Caddyfile -- SellPunch: সেলারদের নিজের ডোমেইন, AWS Lightsail (deploy/edge/README.md)।
# setup.sh এই ফাইলটা হুবহু বসায় (দুটো এক কিনা store/test_domain_proxy.py দেখে) -- বদলালে দুই জায়গায় একসাথে বদলান।
#
# পথ: কাস্টমার → www.rahimfashion.com (DNS: CNAME → shops.sellpunch.com, DNS only) → এই Caddy (SSL এখানে) →
#     https://sellpunch.com (Cloudflare Worker, cloudflare/src/edge.ts) → Django কন্টেইনার।
# মানগুলো /etc/caddy/sellpunch-edge.env থেকে ({$...}):
#   SP_PROXY_KEY   গোপন চাবি -- Cloudflare Worker-এর Secret DOMAIN_PROXY_SECRET-এর সাথে হুবহু এক
#   SP_APP_HOST    sellpunch.com
#   SP_EDGE_HOST   shops.sellpunch.com (এই সার্ভারের নিজের ঠিকানা)
#   SP_ACME_EMAIL  Let's Encrypt-এর নোটিশ যে ইমেইলে যাবে
{
	email {$SP_ACME_EMAIL}
	# নতুন ডোমেইনের সার্টিফিকেট আনার আগে জিজ্ঞেস: "এটা কি কোনো দোকানের?" -- না হলে আনে না (store/domains.py: edge_allows)
	on_demand_tls {
		ask https://{$SP_APP_HOST}/internal/domains/ask/?key={$SP_PROXY_KEY}
	}
	servers {
		# HTTP/3 (UDP) বন্ধ -- ফায়ারওয়ালে UDP 443 খোলা নেই
		protocols h1 h2
	}
}

# এই সার্ভারের নিজের ঠিকানা: Django-র দৈনিক যাচাই /healthz দেখে বোঝে Caddy চালু কিনা; বাকি সব মূল সাইটে
{$SP_EDGE_HOST} {
	handle /healthz {
		respond "sellpunch-edge ok" 200
	}
	handle {
		redir https://{$SP_APP_HOST}{uri} 302
	}
}

# সেলারদের ডোমেইন -- প্রথম ভিজিটে নিজে থেকে Let's Encrypt সার্টিফিকেট, তারপর ৯০ দিন পরপর নিজে নবায়ন
https:// {
	tls {
		on_demand
	}

	@internal path /internal/*
	respond @internal 404

	reverse_proxy https://{$SP_APP_HOST} {
		# Cloudflare sellpunch.com হিসেবেই চেনে; আসল ডোমেইন আর কাস্টমারের IP আলাদা হেডারে, চাবি মিললে Worker সেটা মানে
		header_up Host {$SP_APP_HOST}
		header_up X-SP-Host {host}
		header_up X-SP-Client-IP {remote_host}
		header_up X-SP-Proxy-Key {$SP_PROXY_KEY}
		transport http {
			dial_timeout 10s
			response_header_timeout 120s
		}
	}

	log {
		output file /var/log/caddy/shops-access.log {
			roll_size 20MiB
			roll_keep 5
		}
	}
}

# HTTP (পোর্ট ৮০): সব https-এ। Let's Encrypt-এর যাচাই (/.well-known/acme-challenge/) Caddy নিজে আগেই সামলায়।
http:// {
	redir https://{host}{uri} 308
}
CADDYFILE
install -d -m 755 -o caddy -g caddy /var/log/caddy
if ! (set -a; . "$ENV_FILE"; set +a; caddy validate --config /etc/caddy/Caddyfile.new --adapter caddyfile >/dev/null 2>&1); then
    (set -a; . "$ENV_FILE"; set +a; caddy validate --config /etc/caddy/Caddyfile.new --adapter caddyfile 2>&1 | tail -n 5) || true
    die "The Caddyfile has an error -- nothing was changed"
fi
[ -f /etc/caddy/Caddyfile ] && cp -f /etc/caddy/Caddyfile /etc/caddy/Caddyfile.previous
mv -f /etc/caddy/Caddyfile.new /etc/caddy/Caddyfile
# "caddy validate" root হিসেবে লগ ফাইল খুলে ফেলতে পারে -- তখন caddy ইউজার নিজের লগ খুলতে পারত না
chown -R caddy:caddy /var/log/caddy

say "Installing the sellpunch-edge helper"
cat > /usr/local/bin/sellpunch-edge <<'HELPER'
#!/usr/bin/env bash
# sellpunch-edge -- সার্ভারের ছোট কমান্ড (deploy/edge/setup.sh বসায়)
set -uo pipefail
ENV_FILE=/etc/caddy/sellpunch-edge.env
value() { sudo sed -n "s/^$1=//p" "$ENV_FILE"; }
case "${1:-status}" in
    key)
        echo "DOMAIN_PROXY_SECRET (paste this into the Cloudflare Worker secret, exactly):"
        value SP_PROXY_KEY ;;
    ip)
        curl -fsS --max-time 10 https://checkip.amazonaws.com ;;
    status)
        systemctl --no-pager --lines=0 status caddy | head -n 3
        edge=$(value SP_EDGE_HOST)
        ip=$(curl -fsS --max-time 10 https://checkip.amazonaws.com || echo unknown)
        dns=$(getent ahostsv4 "$edge" | awk 'NR==1{print $1}')
        printf 'Public IP of this server: %s\n' "$ip"
        if [ "$dns" = "$ip" ]; then
            printf 'DNS of %s: %s (points here)\n' "$edge" "$dns"
        else
            printf 'DNS of %s: %s -- NOT this server yet (Cloudflare DNS: A %s, DNS only)\n' "$edge" "${dns:-none}" "$ip"
        fi
        # এই সার্ভারের Caddy-কেই জিজ্ঞেস (--resolve), DNS অন্য জায়গায় থাকলেও ভুল "OK" আসে না
        body=$(curl -fsS --max-time 15 --resolve "$edge:443:127.0.0.1" "https://$edge/healthz" 2>/dev/null || true)
        if [[ $body == *sellpunch-edge* ]]; then
            echo "https://$edge/healthz on this server: OK (certificate works)"
        else
            echo "https://$edge/healthz on this server: NOT YET (needs the DNS above; after changing it wait 5 min, then: sudo systemctl restart caddy)"
        fi ;;
    check)
        domain=${2:?usage: sellpunch-edge check www.example.com}
        echo "Asking SellPunch whether $domain belongs to a shop:"
        curl -s -o /dev/null -w '  HTTP %{http_code} (200 = yes, 404 = no)\n' --max-time 20 \
            "https://$(value SP_APP_HOST)/internal/domains/ask/?key=$(value SP_PROXY_KEY)&domain=$domain"
        echo "Opening https://$domain through this server:"
        curl -sS -o /dev/null -D - --max-time 40 --resolve "$domain:443:127.0.0.1" "https://$domain/healthz/" \
            | grep -iE '^(HTTP|x-sp-edge|location)' || echo "  failed -- see: sellpunch-edge logs" ;;
    logs)
        sudo journalctl -u caddy -n "${2:-60}" --no-pager ;;
    *)
        echo "usage: sellpunch-edge [status|key|ip|check DOMAIN|logs [N]]" ;;
esac
HELPER
chmod 755 /usr/local/bin/sellpunch-edge

say "Starting Caddy"
systemctl enable caddy >/dev/null 2>&1 || true
systemctl restart caddy
sleep 2
systemctl is-active --quiet caddy || { journalctl -u caddy -n 20 --no-pager; die "Caddy did not start -- see the log above"; }
ok "Caddy is running"

IP=$(curl -fsS --max-time 10 https://checkip.amazonaws.com || echo "(see the Lightsail console)")
cat <<DONE

============================================================
 SellPunch domain server is ready.
   Public IP of this server : $IP   (attach a STATIC IP in Lightsail, then use that one)
   Settings                 : $ENV_FILE
 Next (see deploy/edge/README.md):
   1. Lightsail > Networking: open port 443 (HTTPS)
   2. Cloudflare DNS: $SP_EDGE_HOST  A  <static IP>  (DNS only, grey cloud)
   3. Cloudflare Worker secret DOMAIN_PROXY_SECRET = the key below
   4. Check:  sudo sellpunch-edge status
DONE
if [ "${NEW_KEY:-0}" = 1 ]; then
    echo " New key (also shown by: sudo sellpunch-edge key):"
    echo "   $SP_PROXY_KEY"
fi
echo "============================================================"
