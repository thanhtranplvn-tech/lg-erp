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
    local attempt
    for attempt in {1..15}; do
        if systemctl is-active --quiet "$service" &&
           curl --fail --silent --output /dev/null --max-time 2 --noproxy '*' "$health_url"; then
            return 0
        fi
        sleep 1
    done
    return 1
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
previous=$(readlink "$current" || true)
if [[ -n $previous && ${previous##*/} == "$revision".* ]] && health_check; then
    echo "ERP đang chạy bản $revision."
    exit 0
fi

release=$(mktemp -d "$deploy_root/releases/$revision.XXXXXX")
# Allow the service account to read code while keeping the shared database separate.
chmod 0755 "$release"
git -C "$repo" archive "$revision" | (umask 022; tar -x -C "$release")
(
    cd "$release"
    /usr/bin/python3 -m compileall -q .
    /usr/bin/python3 -m unittest discover -s tests -v
)

activate_release "$release"
if sudo -n systemctl restart "$service" && health_check; then
    echo "Đã triển khai $revision."
    exit 0
fi

echo "Bản $revision không khởi động thành công." >&2
if [[ -n $previous ]]; then
    if activate_release "$previous" && sudo -n systemctl restart "$service" && health_check; then
        echo "Đã khôi phục bản ${previous##*/}." >&2
    else
        echo "Không khôi phục được dịch vụ. Kiểm tra nhật ký systemd." >&2
    fi
else
    sudo -n systemctl stop "$service" || true
    unlink "$current"
fi
exit 1
