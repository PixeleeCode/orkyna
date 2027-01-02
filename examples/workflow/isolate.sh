#!/bin/bash
# Aucun montage dans l'espace de noms de l'hôte.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin
case "$1" in T104|T105) ;; *) exit 2;; esac
case "$2" in --probe|--serve) ;; --test-js) [[ "$3" = /* && -x "$3" ]];; *) exit 2;; esac
cd -- "$(dirname -- "$0")"
[[ $(basename "$PWD") == "$1" && ! -L engine && -d engine ]]
root=$(mktemp -d)
trap 'rmdir -- "$root"' EXIT
env -i PATH="$PATH" LANG=C.UTF-8 unshare --user --map-root-user --mount --pid --fork \
    --kill-child --ipc --net --uts --propagation private /bin/bash -euc '
    root=$1
    mount -t tmpfs -o size=32m,nosuid,nodev tmpfs "$root"
    mkdir -p "$root"/{usr/bin,usr/lib,engine}
    bind() {
        mount --bind "$1" "$root$2"
        mount -o remount,bind,ro,nosuid,nodev "$root$2"
    }
    for lib in x86_64-linux-gnu python3.12; do
        mkdir "$root/usr/lib/$lib"
        bind "/usr/lib/$lib" "/usr/lib/$lib"
    done
    ln -s usr/lib "$root/lib"
    mkdir "$root/lib64"
    ln -s /usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2 "$root/lib64/ld-linux-x86-64.so.2"
    for bin in python3.12 setpriv; do
        touch "$root/usr/bin/$bin"
        bind "/usr/bin/$bin" "/usr/bin/$bin"
    done
    if [[ $3 == --test-js ]]; then
        mkdir "$root/driver"
        touch "$root/usr/bin/node" "$root/driver/transport.cjs" "$root/driver/transport.test.cjs"
        bind "$4" /usr/bin/node
        bind "$PWD/extension/transport.cjs" /driver/transport.cjs
        bind "$PWD/transport.test.cjs" /driver/transport.test.cjs
    else
        bind "$PWD/engine" /engine
    fi
    mount -i -n -t tmpfs -o remount,ro,nosuid,nodev tmpfs "$root"
    ulimit -c 0
    ulimit -t 25
    if [[ $3 == --test-js ]]; then
        exec chroot "$root" /usr/bin/setpriv --no-new-privs --bounding-set=-all \
            --inh-caps=-all --ambient-caps=-all /usr/bin/node --permission --allow-fs-read=/driver \
            --max-old-space-size=96 /driver/transport.test.cjs
    fi
    ulimit -v 262144
    exec chroot "$root" /usr/bin/setpriv --no-new-privs --bounding-set=-all \
        --inh-caps=-all --ambient-caps=-all \
        /usr/bin/python3.12 -I -B -S /engine/bridge.py "$2" "$3"
' isolated "$root" "$1" "$2" "${3:-}"
