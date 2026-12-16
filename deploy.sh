#!/usr/bin/env bash
set -euo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
deploy_root=/opt/life-gift-erp
current="$deploy_root/current"
service=life-gift-erp.service
health_url=http://127.0.0.1:8000/

mkdir -p "$deploy_root/releases" "$deploy_root/shared"
exec 9>"$deploy_root/deploy.lock"
if ! flock -n 9; then
    echo "Đang có một lần triển khai khác." >&2
    exit 1
fi

health_check() {
    local release_dir=$1 attempt main_pid served_asset check_workdir=0
    if (( EUID == 0 )) && [[ $(systemctl show "$service" --property=WorkingDirectory --value) == "$current" ]]; then
        check_workdir=1
    fi
    for attempt in {1..15}; do
        if systemctl is-active --quiet "$service" &&
           curl --fail --silent --output /dev/null --max-time 2 --noproxy '*' "$health_url"; then
            if (( check_workdir )); then
                main_pid=$(systemctl show "$service" --property=MainPID --value)
                if [[ $(readlink -e -- "/proc/$main_pid/cwd" 2>/dev/null) != "$release_dir" ]]; then
                    sleep 1
                    continue
                fi
            fi
            if [[ ! -f "$release_dir/quotation-intake.js" ]]; then
                return 0
            fi
            if served_asset=$(curl --fail --silent --max-time 2 --noproxy '*' "${health_url}quotation-intake.js") &&
               [[ $served_asset == "$(<"$release_dir/quotation-intake.js")" ]]; then
                return 0
            fi
        fi
        sleep 1
    done
    return 1
}

pdf_runtime_ready() {
    /usr/bin/python3 -c '
from pathlib import Path
from PIL import Image
from reportlab.pdfbase.ttfonts import TTFont

fonts = Path("/usr/share/fonts/truetype/dejavu")
for name in ("DejaVuSerif.ttf", "DejaVuSerif-Bold.ttf"):
    TTFont(name, str(fonts / name))
' >/dev/null 2>&1
}

ensure_pdf_runtime() {
    if pdf_runtime_ready; then
        return 0
    fi
    if (( EUID == 0 )) && command -v apt-get >/dev/null; then
        echo 'Đang cài ReportLab, Pillow và phông DejaVu để xuất báo giá PDF.'
        apt-get update
        DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3-reportlab python3-pil fonts-dejavu-core
    fi
    if ! pdf_runtime_ready; then
        echo 'Thiếu thư viện hoặc phông PDF. Trên Ubuntu chạy lệnh sau bằng root:' >&2
        echo 'apt-get install -y --no-install-recommends python3-reportlab python3-pil fonts-dejavu-core' >&2
        return 1
    fi
}

service_control() {
    if (( EUID == 0 )); then
        systemctl "$@"
    else
        sudo -n systemctl "$@"
    fi
}

activate_release() {
    local link_dir
    link_dir=$(mktemp -d "$deploy_root/.activate.XXXXXX") || return 1
    if ln -s -- "$1" "$link_dir/current" && mv -Tf -- "$link_dir/current" "$current"; then
        rmdir -- "$link_dir"
        return 0
    fi
    unlink "$link_dir/current" 2>/dev/null || true
    rmdir -- "$link_dir"
    return 1
}

# Check that the unit is installed before changing the active release.
if [[ $(systemctl show "$service" --property=LoadState --value) != loaded ]]; then
    echo "Hãy cài $service theo README trước khi triển khai." >&2
    exit 1
fi

GIT_TERMINAL_PROMPT=0 git -C "$repo" fetch --no-tags origin refs/heads/main
revision=$(git -C "$repo" rev-parse --verify 'FETCH_HEAD^{commit}')
previous=''
if [[ -L "$current" ]]; then
    previous=$(readlink -e -- "$current" || true)
fi
if git -C "$repo" cat-file -e "$revision:quotation_pdf.py" 2>/dev/null; then
    ensure_pdf_runtime
fi
if [[ -n $previous && ${previous##*/} == "$revision".* ]] && health_check "$previous"; then
    echo "ERP đang chạy bản $revision."
    exit 0
fi

release=$(mktemp -d "$deploy_root/releases/$revision.XXXXXX")
# Allow the service account to read code while keeping the shared database separate.
chmod 0755 "$release"
git -C "$repo" archive "$revision" | (umask 022; tar -x -C "$release")
test_log=$(mktemp "$deploy_root/test-$revision.XXXXXX")
echo "Kiểm thử bản $revision trước khi kích hoạt. Nhật ký tạm ở $test_log"
# Keep HTTP worker threads off the SSH terminal. Only the test runner emits
# progress. Retain a private log if the tests fail. pipefail protects activation.
if ! (
    cd "$release" &&
    /usr/bin/python3 -m compileall -q . &&
    /usr/bin/python3 -m unittest discover -s tests -v -b -f
) 2>&1 | tee "$test_log"; then
    grep -E '^(ERROR|FAIL): ' "$test_log" >&2 || true
    echo "Kiểm thử bản $revision thất bại. Nhật ký đầy đủ ở $test_log" >&2
    exit 1
fi
unlink "$test_log"

activate_release "$release"
if service_control restart "$service" && health_check "$release"; then
    echo "Đã triển khai $revision."
    exit 0
fi

echo "Không xác minh được bản $revision qua dịch vụ ERP trên cổng 8000." >&2
if [[ -n $previous ]]; then
    if activate_release "$previous" && service_control restart "$service" && health_check "$previous"; then
        echo "Đã khôi phục bản ${previous##*/}." >&2
    else
        echo "Không khôi phục được dịch vụ. Kiểm tra nhật ký systemd." >&2
    fi
else
    service_control stop "$service" || true
    unlink "$current"
fi
exit 1
