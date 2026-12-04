#!/usr/bin/env bash
# 生成本机局域网 HTTPS 证书（本地 CA + 服务器证书），供手机访问。
# 产物在 frontend/.certs/：ca.crt（装到手机上信任）、server.crt、server.key。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="$HERE/../frontend/.certs"
mkdir -p "$OUT"

# 枚举本机 IPv4，写进证书的 SAN；换了网络就重新跑一次。
IPS="$(python3 - <<'PY'
import socket
found = ["127.0.0.1"]
try:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(0.2)
    s.connect(("8.8.8.8", 80))
    ip = s.getsockname()[0]
    s.close()
    if ip not in found:
        found.append(ip)
except OSError:
    pass
try:
    for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
        ip = info[4][0]
        if ip not in found and not ip.startswith("127."):
            found.append(ip)
except OSError:
    pass
print(",".join(f"IP:{ip}" for ip in found))
PY
)"

SAN="DNS:localhost,DNS:sena.local,IP:::1,$IPS"
echo "SAN: $SAN"

if [[ ! -f "$OUT/ca.key" ]]; then
  openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 3650 \
    -keyout "$OUT/ca.key" -out "$OUT/ca.crt" \
    -subj "/CN=Sena Local CA" >/dev/null 2>&1
  echo "生成 CA: $OUT/ca.crt"
fi

openssl req -newkey rsa:2048 -sha256 -nodes \
  -keyout "$OUT/server.key" -out "$OUT/server.csr" \
  -subj "/CN=sena.local" >/dev/null 2>&1

cat > "$OUT/san.cnf" <<EOF
subjectAltName=$SAN
extendedKeyUsage=serverAuth
EOF

# iOS 要求服务器证书有效期不超过 825 天，这里取 820。
openssl x509 -req -in "$OUT/server.csr" \
  -CA "$OUT/ca.crt" -CAkey "$OUT/ca.key" -CAcreateserial \
  -out "$OUT/server.crt" -days 820 -sha256 \
  -extfile "$OUT/san.cnf" >/dev/null 2>&1

rm -f "$OUT/server.csr" "$OUT/san.cnf"
chmod 600 "$OUT"/*.key

echo
echo "证书已生成：$OUT"
openssl x509 -in "$OUT/server.crt" -noout -subject -ext subjectAltName | sed 's/^/  /'
echo
echo "手机首次访问：打开 https://<本机IP>:8123 ，证书警告选「继续访问」。"
echo "想彻底去掉警告：把 $OUT/ca.crt 装到手机（iOS: 描述文件+证书信任设置 / Android: 安装 CA 证书）。"
