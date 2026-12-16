#!/bin/bash
set -u
export PYTHONDONTWRITEBYTECODE=1

source_dir=${1:?usage: install.sh SOURCE_DIR [rehearse]}
mode=${2:-install}
cfg=$HOME/apps/home-assistant/config
venv=$HOME/apps/home-assistant/venv/bin
target=custom_components/ac_infinity_local
keep=(-a --exclude='/home-assistant_v2.db*' --exclude='/home-assistant.log*' --exclude='__pycache__/')

check() {
    local out rc
    out=$(PYTHONPATH=$HOME/apps/home-assistant/pyshadow timeout 180 "$venv/hass" --script check_config -c "$1" 2>&1)
    rc=$?
    if [ $rc -ne 0 ] || grep -qiE 'failed config|general errors|invalid config' <<< "$out"; then
        echo "$out"
        return 1
    fi
    echo "check_config ok"
}

put() {
    mkdir -p "$1/custom_components"
    rsync -a --delete --exclude='__pycache__/' "$source_dir/" "$1/$target/"
}

mkdir -p "$HOME/temp/opencode"
work=$(mktemp -d "$HOME/temp/opencode/ac-infinity-local.XXXXXX") || exit 1
trap 'rm -rf "$work"' EXIT

date
if [ "$mode" = rehearse ]; then
    rsync "${keep[@]}" "$cfg/" "$work/rehearsal/" && put "$work/rehearsal" && check "$work/rehearsal"
    echo "exit $?"
    diff -rq "$cfg" "$work/rehearsal" | grep -vE '__pycache__|home-assistant(_v2)?\.(db|log)'
    exit 0
fi

case $(date +%M) in 59|00) echo "too close to a light time, nothing changed"; exit 1;; esac
systemctl is-active -q borg-nas.service && { echo "backup running, nothing changed"; exit 1; }
echo "stopping $(date +%T)"
sudo -n systemctl stop home-assistant.service || exit 1
ok=1
if [ -e "$cfg/$target" ]; then
    mv "$cfg/$target" "$work/previous" || ok=0
fi
if ((ok)); then
    put "$cfg" && check "$cfg" || ok=0
    if ((!ok)); then
        echo "RESTORING the previous state"
        rm -rf "${cfg:?}/$target"
        [ -e "$work/previous" ] && mv "$work/previous" "$cfg/$target"
    fi
else
    echo "could not move the old integration aside, nothing changed"
fi
sudo -n systemctl start home-assistant.service
echo "started $(date +%T), ok=$ok"
exit $((1 - ok))
