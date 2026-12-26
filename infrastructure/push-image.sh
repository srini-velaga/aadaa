#!/bin/sh
# Upload an image that was just built. In Cloud Shell, Docker's own upload can be refused
# while other connections work. Then crane, a tool by Google, uploads the same image.
set -eu

if [ "$#" -ne 1 ]; then
    echo "usage: $0 IMAGE" >&2
    exit 2
fi
if docker push "$1"; then
    exit
fi
if [ "$(uname -sm)" != "Linux x86_64" ]; then
    echo "Docker could not upload $1." >&2
    exit 1
fi

echo "Docker could not upload it. Trying with crane." >&2
version=v0.22.1
sum=0ab7a1d6932a213aed964ce97666c3077fe691c8606413674a8b3e0b9ec4cda0
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
trap 'exit 1' HUP INT TERM
curl -fsSL --retry 3 --max-time 120 -o "$work/crane.tgz" \
    "https://github.com/google/go-containerregistry/releases/download/$version/go-containerregistry_Linux_x86_64.tar.gz"
echo "$sum  $work/crane.tgz" | sha256sum -c - >&2
tar -xzf "$work/crane.tgz" -C "$work" crane
docker save -o "$work/image.tar" "$1"
for _ in 1 2 3; do
    if "$work/crane" push "$work/image.tar" "$1"; then
        exit
    fi
    sleep 10
done
echo "crane could not upload $1 either." >&2
exit 1
