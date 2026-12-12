#!/bin/sh
set -eu
cd "$(dirname "$0")"

version=3.37.2-2ubuntu0.8
for package in libsqlite3-0 libsqlite3-dev; do
    archive="${package}_${version}_arm64.deb"
    expected=$(apt-cache show "${package}:arm64=${version}" | awk '/^SHA256: / {print $2; exit}')
    if [ -z "$expected" ]; then
        echo "No SHA-256 in the board's APT index for $archive" >&2
        exit 1
    fi
    printf '%s  %s\n' "$expected" "$archive" | sha256sum -c -
done
