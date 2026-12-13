#!/usr/bin/env bash
set -euo pipefail
umask 077

if (( EUID != 0 )); then
    echo 'Cần quyền root để cài lịch sao lưu.' >&2
    exit 1
fi
base=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
db=/opt/life-gift-erp/shared/life-gift.sqlite3
tool=/usr/local/lib/life-gift-erp/secure_backup.py
unit=life-gift-erp-backup
[[ -s "$db" && ! -L "$db" ]] || { echo "Kiểm tra lại $db trước khi cài." >&2; exit 1; }
if ! /usr/bin/python3 -I -c 'from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes' 2>/dev/null; then
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3-cryptography
fi

# Only the two timestamps are visible to the ERP account.
install -d -o root -g root -m 0755 /var/lib/life-gift-erp-backup
install -d -o root -g root -m 0700 /var/backups/life-gift-erp /usr/local/lib/life-gift-erp
if [[ ! -d /etc/life-gift-erp ]]; then
    install -d -o root -g root -m 0700 /etc/life-gift-erp
fi
install -o root -g root -m 0600 "$base/secure_backup.py" "$tool"
/usr/bin/python3 -I -B "$tool" init
for suffix in service timer; do
    install -o root -g root -m 0644 "$base/deploy/$unit.$suffix" "/etc/systemd/system/$unit.$suffix"
done
systemctl daemon-reload
systemd-analyze verify "/etc/systemd/system/$unit.service" "/etc/systemd/system/$unit.timer"
if ! systemctl start "$unit.service"; then
    journalctl -u "$unit.service" -n 15 --no-pager
    exit 1
fi
systemctl enable --now "$unit.timer"
systemctl is-active --quiet "$unit.timer"
systemctl list-timers --all "$unit.timer" --no-pager
echo 'Đã sao lưu và khôi phục thử. Hãy cất riêng bản dự phòng /etc/life-gift-erp/backup.key ngoài VPS.'
echo 'Bản sao hiện ở /var/backups/life-gift-erp/ trên cùng VPS.'
