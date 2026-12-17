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
unavailable on Linux. Windows-only mod installers and Nexus protocol
registration are also outside this build's scope.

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
