#!/usr/bin/env bash
# Optional workaround for Wine's E5002 compiling the Fabula-Lous effects.
# Get only the x86 compiler from Microsoft's SDK. Never ship it in our archive.
set -euo pipefail
if [[ $# != 1 || ! -d "$1" ]]; then
    echo "Usage: $0 '/path/to/the/folder/containing/the/game/exe'" >&2
    exit 2
fi
cd -- "$1"
if [[ ! -f ffxiiiimg.exe && ! -f ffxiii2img.exe && ! -f LRFF13.exe ]]; then
    echo "No supported game executable in $PWD" >&2
    exit 2
fi

sha=efbdbbcd0d954f8fdc53467de5d89ad525e4e4a9cfff8a15d07c6fdb350c407f
target=d3dcompiler_47.dll
if [[ -e "$target" || -L "$target" ]]; then
    echo "Keeping the existing $target. Checking whether it matches the SDK build."
    echo "$sha  $target" | sha256sum -c -
    exit
fi

tmp=$(mktemp -d .aoo-compiler.XXXXXXXX)
trap 'rm -rf "$tmp"' EXIT
curl -fsSL --retry 2 -o "$tmp/sdk.cab" \
    https://download.microsoft.com/download/B/0/C/B0C80BA3-8AD6-4958-810B-6882485230B5/standalonesdk/Installers/2630bae9681db6a9f6722366f47d055c.cab
cabextract -p -F fila319f706acfa16d6707473ebf29bdc7f "$tmp/sdk.cab" > "$tmp/$target"
echo "$sha  $tmp/$target" | sha256sum -c -
mv -n "$tmp/$target" "$target"
echo "$sha  $target" | sha256sum -c -
