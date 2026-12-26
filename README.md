<img src="docs/banner.jpg" alt="ArmyOfOne" width="100%">

**All-in-one fixes and mod manager for the Final Fantasy XIII trilogy (XIII,
XIII-2 and Lightning Returns) on Steam.**

[![Downloads](https://img.shields.io/github/downloads/KarpTheMagikarp/ArmyOfOne/total)](../../releases)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)

<picture>
  <source media="(max-width: 768px)" srcset="docs/demo-mobile.avif">
  <img src="docs/demo.avif" alt="ArmyOfOne patching Final Fantasy XIII, from the start screen to all patches applied">
</picture>

Check out the full demo on YouTube!

<a href="https://www.youtube.com/watch?v=aKCYXz3vQlw"><img src="docs/video-thumb.jpg" alt="Play the ArmyOfOne demo video on YouTube"></a>

The Final Fantasy XIII trilogy on Steam unfortunately needs a pile of community
fixes before it runs the way it should, and setting them up usually means an
evening of guides, file copying and batch scripts. I wanted to fix this so it's
easier to get the games up and running, for newcomers and for anyone who just
wants to come back without the hassle. Enjoy!

## What you get

- The essential fixes, already set up for you, so you get smoother frame
  pacing and the memory fix the games need for XIII, XIII-2 and Lightning
  Returns, plus proper graphics options on XIII and XIII-2.
- Full drop-in mod support. Drop a mod right onto the window, even the big ones
  like the FF XIII HD Project or FF XIII-2 HD, and pick what you want. No
  command prompts, and it backs everything up first.
- Mouse support for Lightning Returns, since it shipped without any, plus my own
  engine fixes, so its noticeable stutter is gone.
- Sharper shadows and ambient occlusion for Lightning Returns, drawn in before
  the game's fog and glow, so it keeps its look and just stops looking flat.
  They come with its Fabula-Lous row, and Settings tunes or turns off either.
- Save Anywhere for XIII if you want it, so you can save from the pause menu
  while you're exploring and load right back where you were standing.
- Fixed audio for XIII-2, plus an optional visual preset I made for all three
  games.
- Other mods in one place. The ones I recommend have a button that opens their
  page and installs the download once it finishes, and you can drop anything
  else right onto the window.
- And everything comes back off, so if you remove a mod or undo everything, the
  game goes right back to how it was.

## Get started

1. Download `ArmyOfOne-windows.zip` from [Releases](../../releases/latest) and
   extract it.
2. Run `ArmyOfOne.exe`.
3. Pick a game and hit Apply, that's it!

You'll need Windows 10 or 11, 64-bit. The first time you open it, Windows will
probably show a SmartScreen warning since the app isn't code signed, just click
**More info** and then **Run anyway**. If your antivirus gets nervous or you
run into anything else on the first run, I put notes for that in
[docs/windows.md](docs/windows.md).

### Linux

1. Start each game once from Steam and close it, so Proton sets it up.
2. Download `ArmyOfOne-x86_64.AppImage`, and allow it to run: right click >
   Properties > Permissions, or `chmod +x ArmyOfOne-x86_64.AppImage`.
3. Run it, pick a game and hit Apply. There are no launch options to paste.

It needs a 64-bit system from 2022 or later (glibc 2.34) and the Steam versions
of the games. What's different from Windows is in [docs/linux.md](docs/linux.md).

## Something broke?

Sorry about that! Open an issue and attach the log for whatever broke, and I'll
take a look when I can:

- The patcher: `%LOCALAPPDATA%\FFXIIITrilogyPatcher\patcher.log`
- NovaFix: `NovaFix.log` next to the game's exe (XIII: `white_data\prog\win\bin`, XIII-2: `alba_data\prog\win\bin`, LR: the game's main folder)
- ArmyOfOne's own add-ons (Save Anywhere, XIII-2's audio fix, LR's mouse, shadows and engine fixes): each one's `.log` in its folder under `addons` next to NovaFix (like `addons\lr-engine-fixes`)

The patcher's log already hides your Windows user name and Nexus details, but
give any log a quick skim before posting it since issues are public.

It helps a ton if you tell me what you clicked right before it broke too. And
if you just want everything undone, open **More** and hit **Back to vanilla**.
It takes off everything ArmyOfOne installed and moves any other mods sitting
next to the game's exe into an `ArmyOfOne backup` folder in your game folder, so
nothing gets lost and you can move one back whenever. Mods packed into the
game's files by hand stay put, Verify in Steam undoes those. The old
`ArmyOfOne.exe ffxiii --revert` still works too, it just leaves your other mods
where they are.

## Under the hood

For anyone curious about how it all works:

- It's a Python app with a web UI (pywebview), packaged with PyInstaller
- Native C++ add-ons hook into the games directly for Lightning Returns' mouse
  support, stutter fixes, shadows and ambient occlusion, Save Anywhere, XIII-2's
  audio fix, and a DLL shim that lets XIII's memory fix get past its DRM check
- It reads and writes the games' packed archive format itself, and every change
  gets journalled so it can be undone byte for byte
- Mods that come with their own `.bat` installers get run through the patcher's
  own interpreter against a read-only view of the game, so a broken script can't
  mess up your install. Any programs the script calls still run on your PC like
  normal though, so stick to mods from places you trust
- Automated tests that run on every push

If you want to build it yourself or dig into how each part works, start with
[docs/building.md](docs/building.md) and the rest of [docs/](docs).

## Credits

A huge thank you to Kartin8 for [NovaFix](https://github.com/Kartin8/FF13NovaFix),
the core fix this whole patcher is built around, and for letting me ship it
with ArmyOfOne.

Also included:

- ReShade by crosire, plus the SMAA, LumaSharpen, Curves and Vibrance shaders
  from CeeJay.dk's [SweetFX](https://github.com/CeeJayDK/SweetFX)
- The archive cipher is a port of Surihix's
  [WhiteCryptTool](https://github.com/Surihix/WhiteCryptTool), and the archive
  layout comes from his [WhiteBinTools](https://github.com/Surihix/WhiteBinTools),
  so a big thanks to him too

Thanks to dendonflo as well! ArmyOfOne works alongside his Savior's Patch and
HD Fonts and GUI if you install them yourself. Some people prefer
[Savior's Patch](https://www.nexusmods.com/lightningreturnsfinalfantasy13/mods/36)
for Lightning Returns since it packs in a lot more, like softer shadows, denser
crowds and a ton of extra graphics options, so if that's you, just drop it into
the Mods tab and ArmyOfOne will let it handle anything it already covers.

The licences, and the tools whose behaviour the patcher reimplements, are all in
[docs/credits.md](docs/credits.md). ArmyOfOne isn't affiliated with Square Enix.

ArmyOfOne, Copyright (C) 2026 Cody Le ([KarpTheMagikarp](https://github.com/KarpTheMagikarp)).
Licensed under [GPL-3.0](LICENSE).
 
Thanks for checking it out!
