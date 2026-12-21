# ArmyOfOne on Linux (experimental)

Run the patcher on the Linux desktop. Steam still runs the games through Proton.

1. Install the game in Steam, start it once, then quit the game and its launcher.
2. In Steam, open the game's **Properties → General → Launch Options**. To load
   the local NovaFix DLL and XIII's compatibility shim, use the line for your
   game below. If you already have options, merge the DLL overrides and keep
   a single `%command%`.
3. Extract `ArmyOfOne-linux.tar.gz`, open the ArmyOfOne folder and run
   `./ArmyOfOne`. Choose the game and click **Apply**, then **Launch game**.
   To undo, use **More → Back to vanilla** and remove the overrides you added.

**Final Fantasy XIII**

    WINEDLLOVERRIDES="d3d9,dinput8=n,b" %command%

**XIII-2 and Lightning Returns**

    WINEDLLOVERRIDES="d3d9=n,b" %command%

Check for a fresh `NovaFix.log` beside the game executable after launch.
If the game fails to start, revert the patches and restore your original
launch options. The Windows crash monitor and automatic 4GB rollback are
unavailable on Linux. Download Nexus archives manually. This build does
not register the Nexus protocol.

## Optional HD packs

For HD Fonts & GUI, add `version` to the game's overrides. For example,
XIII with the shader compiler and fonts uses
`WINEDLLOVERRIDES="d3d9,dinput8,d3dcompiler_47,version=n,b" %command%`.

The HD texture packs for XIII and XIII-2 run Windows programs from the
download. Use only a trusted copy. Extract the full standalone pack to a
writable folder and keep it there for later changes. ArmyOfOne uses
`wine` on PATH. To use the Wine executable from a native Steam installation
instead, start ArmyOfOne like this, adjusting the Proton version as needed.

    export ARMYOFONE_WINE="$HOME/.local/share/Steam/steamapps/common/Proton 11.0/files/bin/wine"
    export ARMYOFONE_WINEPREFIX="$HOME/.local/share/ArmyOfOne/hd-wine"
    mkdir -p "$ARMYOFONE_WINEPREFIX"
    ./ArmyOfOne

The separate prefix keeps the tools' Wine settings out of your game
prefixes. It does not sandbox the tools. Keep the game closed until the
installation finishes. If you also use HD Models Plus for XIII, install it
first and leave playable characters out of the texture pack selection.

## Fabula-Lous Shader on Proton

If the game opens but the picture is unchanged, check `ReShade/ReShade.log`
beside the game executable. On Proton 11, Wine's compiler can report
`E5002` for all three effects. With the game closed, use the optional helper
from the extracted archive. For example, for XIII in the default Steam library
run the following command.

    ./install_shader_compiler.sh "$HOME/.local/share/Steam/steamapps/common/FINAL FANTASY XIII/white_data/prog/win/bin"

For XIII-2 use the folder containing `ffxiii2img.exe`, and for Lightning
Returns use the one containing `LRFF13.exe`. The helper needs `curl` and
`cabextract`. It downloads the 32-bit compiler from Microsoft's SDK, checks
its SHA-256 and leaves any existing copy alone.

Add `d3dcompiler_47` to the override list above. For example, XIII uses
`WINEDLLOVERRIDES="d3d9,dinput8,d3dcompiler_47=n,b" %command%`.
Restart the game and check the new log for successful compilation of
SMAA, LumaSharpen and FabulaLous. The helper is separate from Apply.
To undo it, remove only the `d3dcompiler_47.dll` it added beside the game
executable and remove its override.

## Desktop requirements

Use Python 3.10 or newer with PyGObject, GTK 3 and WebKit2GTK 4.1, plus
`xdg-open` with Steam registered for `steam://` links. Bazzite 45 KDE
includes these. The archive bundles the other Python packages. No root
access, pip install or Proton prefix changes are needed to run it.

Native and Flatpak Steam libraries are detected automatically. If a game
is missing, click the path in the app and select its install directory.
For a read-only check, run `./ArmyOfOne --doctor` or
`./ArmyOfOne ffxiii --dry-run` from the extracted directory.
The log is in `~/.local/share/FFXIIITrilogyPatcher/patcher.log` by default,
or under `$XDG_DATA_HOME/FFXIIITrilogyPatcher`.
