#!/bin/sh
# Run the Vercel tool, only as the lock file in vercel/ has it.
set -eu

tool=$(dirname "$0")/vercel
if [ ! "$tool/node_modules/.package-lock.json" -nt "$tool/package-lock.json" ]; then
    npm ci --prefix "$tool" --ignore-scripts --no-audit --no-fund >&2
fi
for program in "$tool"/node_modules/@vercel/vc-native-*/bin/vercel; do
    if [ -x "$program" ]; then exec "$program" "$@"; fi
done
# npm reports success although it skipped a package that it could not download.
rm -rf "$tool/node_modules"
echo "Vercel's tool was not installed. Try again, in Cloud Shell or on a Mac with an Apple chip." >&2
exit 1
