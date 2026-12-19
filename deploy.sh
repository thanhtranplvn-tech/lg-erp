#!/usr/bin/env bash
set -euo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
deploy_root=/opt/life-gift-erp
current="$deploy_root/current"
service=life-gift-erp.service
health_url=http://127.0.0.1:8000/

latest="$deploy_root/deploy-latest"
lock="$deploy_root/deploy.lock"

show_run() {
    local run=$1 mode=$2 line code last=$SECONDS
    if [[ -z $run || ! -f "$run/log" ]]; then
        if [[ -f "$lock" ]] && ! flock -n "$lock" true; then
            echo "Đang triển khai bằng lệnh cũ. Chưa có nhật ký theo dõi."
        else
            echo "Chưa có lần triển khai nào bằng lệnh mới."
        fi
        return 1
    fi
    echo "Nhật ký triển khai $run/log"
    if [[ $mode == --follow ]]; then
        exec 8<"$run/log"
    elif [[ -s "$run/stage" ]]; then
        cat "$run/stage"
    fi
    while :; do
        if [[ $mode == --follow ]]; then
            while IFS= read -r line <&8; do
                printf '%s\n' "$line"
                last=$SECONDS
            done
        else
            tail -n 12 "$run/log"
        fi
        if [[ -s "$run/exit" ]]; then
            code=$(<"$run/exit")
            if [[ $mode == --follow ]]; then
                cat <&8
            fi
            if [[ $code == 0 ]]; then
                echo "Đã hoàn tất."
            else
                echo "Triển khai thất bại (mã $code). Xem $run/log" >&2
            fi
            return "$code"
        fi
        if [[ ! "$run" -ef "$latest" ]] || flock -n "$lock" true; then
            # The worker may have finished between the exit-file and lock checks.
            if [[ -s "$run/exit" ]]; then continue; fi
            echo "Triển khai đã dừng đột ngột. Kiểm tra nhật ký trước khi chạy lại." >&2
            return 1
        fi
        if [[ $mode == --status ]]; then
            echo "Đang triển khai. Dùng --follow để theo dõi tiếp."
            return 0
        fi
        if (( SECONDS - last >= 20 )); then
            echo "Vẫn đang chạy · Đã theo dõi ${SECONDS} giây. Có thể đóng PuTTY."
            last=$SECONDS
        fi
        sleep 1
    done
}

case ${1:-} in
    --status|--follow)
        show_run "$(readlink -e "$latest" || true)" "$1"
        exit 0 ;;
    ''|--start)
        mkdir -p "$deploy_root/releases" "$deploy_root/shared"
        exec 9>"$lock"
        if ! flock -n 9; then
            echo "Đang có một lần triển khai khác. Xem tiến độ bằng bash $repo/deploy.sh --status" >&2
            exit 1
        fi
        for tool in nohup setsid timeout; do
            if ! command -v "$tool" >/dev/null; then
                echo "Thiếu lệnh $tool trên máy chủ." >&2
                exit 1
            fi
        done
        run=$(mktemp -d "$deploy_root/deploy-run.XXXXXX")
        : >"$run/log"
        ln -s "$run" "$run/latest"
        mv -Tf "$run/latest" "$latest"
        # Only the worker keeps the lock. Its terminal, input and output are independent of SSH.
        nohup setsid -f bash "$repo/deploy.sh" --worker "$run" </dev/null >>"$run/log" 2>&1
        exec 9>&-
        echo "Đã khởi chạy. Có thể đóng PuTTY. Xem lại bằng bash $repo/deploy.sh --status"
        if [[ ${1:-} == --start ]]; then exit 0; fi
        show_run "$run" --follow
        exit 0 ;;
    --worker)
        run=${2:?}
        if [[ ! /proc/$$/fd/9 -ef "$lock" || ! "$run" -ef "$latest" ]] || ! flock -n 9; then
            echo "Không giữ được khóa triển khai." >&2
            exit 1
        fi ;;
    *)
        echo "Cách dùng: bash $repo/deploy.sh [--start|--status|--follow]" >&2
        exit 2 ;;
esac

stage='Khởi động'
activating=0
finish() {
    local code=$?
    if (( code == 124 )); then
        echo "Quá thời gian chờ ở bước $stage." >&2
    fi
    if (( code != 0 )); then
        echo "Dừng ở bước $stage · Mã $code · Sau ${SECONDS} giây." >&2
        if (( ! activating )); then
            echo 'Chưa chuyển sang bản mới.' >&2
        fi
    fi
    printf '%s\n' "$code" >"$run/result"
    mv "$run/result" "$run/exit"
}
trap finish EXIT
step() {
    stage=$1
    echo "[$(date '+%F %T')] $stage" >"$run/stage"
    cat "$run/stage"
}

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
step 'Kiểm tra dịch vụ ERP'
if [[ $(systemctl show "$service" --property=LoadState --value) != loaded ]]; then
    echo "Hãy cài $service theo README trước khi triển khai." >&2
    exit 1
fi

step 'Lấy mã mới nhất từ GitHub'
GIT_TERMINAL_PROMPT=0 timeout -k 10s 180s git -C "$repo" fetch --no-tags origin refs/heads/main
revision=$(git -C "$repo" rev-parse --verify 'FETCH_HEAD^{commit}')
step "Kiểm tra môi trường bản $revision"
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

step 'Chuẩn bị bản mới và biên dịch Python'
release=$(mktemp -d "$deploy_root/releases/$revision.XXXXXX")
# Allow the service account to read code while keeping the shared database separate.
chmod 0755 "$release"
git -C "$repo" archive "$revision" | (umask 022; tar -x -C "$release")
# Compile without leaving a bytecode cache in every historical release.
(cd "$release" && timeout -k 10s 180s /usr/bin/python3 -B -c '
from pathlib import Path
for path in Path(".").rglob("*.py"):
    compile(path.read_bytes(), str(path), "exec")
')
step "Kiểm thử bản $revision trước khi kích hoạt"
(cd "$release" && PYTHONDONTWRITEBYTECODE=1 timeout -k 30s 60m /usr/bin/python3 -u deploy/check_tests.py)

step 'Kích hoạt và kiểm tra bản mới'
activating=1
activate_release "$release"
if service_control restart "$service" && health_check "$release"; then
    echo "Đã triển khai $revision."
    exit 0
fi

echo "Không xác minh được bản $revision qua dịch vụ ERP trên cổng 8000." >&2
if [[ -n $previous ]]; then
    echo 'Đang khôi phục bản trước do kiểm tra dịch vụ thất bại.' >&2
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
