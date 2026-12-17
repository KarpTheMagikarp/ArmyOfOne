#!/usr/bin/env bash
# Build on Linux. Only GTK, WebKit and the Python GI bindings come from the host.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p dist
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
app=$stage/ArmyOfOne
mkdir "$app"

# Avoid including local state, bytecode or downloads. Generate the fallback in
# the staged copy so the build leaves the checkout unchanged.
git ls-files -z -- patcher assets ui manifests shell.py main.py app.ico app.manifest \
    LICENSE LICENSING.md tools/build_ui_manifest.py | tar --null -T - -cf - | tar -C "$app" -xf -
python3 "$app/tools/build_ui_manifest.py"
rm "$app/tools/build_ui_manifest.py"
rmdir "$app/tools"
install -m 755 tools/ArmyOfOne "$app/ArmyOfOne"
install -m 755 tools/install_shader_compiler.sh "$app/"
cp docs/linux.md "$app/README.md"
python3 -m pip install --no-compile --target "$app/vendor" -r requirements.txt
rm -rf "$app/vendor/bin"
python3 tools/check_bundle.py "$app"
tar -C "$stage" -czf dist/ArmyOfOne-linux.tar.gz ArmyOfOne
