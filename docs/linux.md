# Linux notes

The AppImage is the same app as the Windows exe with its own Python and Qt
inside. The window is QtWebEngine where Windows has WebView2, and the games run
under Proton as they did before.

## Requirements

- x86-64 with glibc 2.34 or later: Ubuntu 22.04, Debian 12, Fedora 35, SteamOS
  3 and anything newer. A few libraries Qt needs that not every desktop has are
  in the AppImage and used only when the system hasn't got them.
- The Steam versions of the games, from the native Steam or its Flatpak. Steam
  libraries on other drives are read from `libraryfolders.vdf` as on Windows.
- Each game started once first. Proton makes the game's prefix then, and Steam
  installs DirectX into it. Applying before that works too, and the parts that
  need the prefix go in the next time the app is opened or launches the game.
- Wine or any Proton, only for mods whose own Windows program has to run (the
  HD model packs). It gets a prefix of its own, never a game's.

## What the app does differently

- **No launch options.** Proton loads NovaFix's `d3d9.dll` from the game's
  folder by itself. For any other DLL a mod puts beside the exe
  (`dinput8.dll`, `version.dll`...) the app writes the override into the game's
  own prefix, for that exe alone (`AppDefaults\<exe>\DllOverrides` in
  `user.reg`). One you set yourself is left as you set it, and Revert takes
  ours out. See `patcher/proton.py`.
- **The 4GB patch is left off.** Proton already gives 32-bit games the full
  4GB (`PROTON_FORCE_LARGE_ADDRESS_AWARE`, on by default), so the exe stays as
  Steam shipped it and the row says so.
- **Shaders.** Wine's `d3dcompiler_47` can't build ReShade's effects. With the
  Fabula-Lous row on, a copy of Microsoft's `d3dcompiler_43` from the game's
  own prefix, where Steam put it, goes beside the exe under that name. It comes
  out with the row.
- **Nexus downloads.** The first run adds
  `~/.local/share/applications/armyofone-nxm.desktop` for `nxm://` links,
  unless another mod manager has them. Moving the AppImage and running it again
  corrects the path.

## If something doesn't work

- **It doesn't start.** Run it from a terminal to see why. Without FUSE,
  `./ArmyOfOne-x86_64.AppImage --appimage-extract-and-run` does without it.
- **A dark or flickering window.** Try `--no-gpu`.
- **The app says a prefix is in use.** Wine keeps the registry in memory while
  the game runs, so the change waits until it's closed.

The same command line as the exe works: `--doctor`, `--revert`, `--dry-run`.

## Where settings live

`~/.local/share/FFXIIITrilogyPatcher` (or under `XDG_DATA_HOME`). A
`portable.txt` beside the AppImage keeps everything beside it instead.
