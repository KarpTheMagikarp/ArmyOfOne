/* The portfolio's live demo, a pretend patcher so the drawers can be clicked
   through in a browser. Only runs with ?demo, which the app never passes.

   All of it is made up: nothing's read off the visitor's PC and nothing's sent
   anywhere. The settings rows were captured from novafix_config against a
   stand-in install, so they're shaped like the real ones, and anything that
   would write says the demo can't rather than faking a success. Calls left out
   (apply, the Nexus ones) fall back to index.html's own browser paths. */
(() => {
  if (!/[?&]demo\b/.test(location.search)) return;

  // the demo sits inside the portfolio and nothing in it scrolls the page, so without this a scroll over it falls
  // through to the page underneath and drags the whole site along
  document.documentElement.style.overscrollBehavior = "none";

  const STEAM = "C:\\Program Files (x86)\\Steam\\steamapps\\common\\";
  const GAMES = {
    "ff13": { name: "Final Fantasy XIII", folder: "FINAL FANTASY XIII" },
    "ff13-2": { name: "Final Fantasy XIII-2", folder: "FINAL FANTASY XIII-2" },
    "lr": { name: "Lightning Returns: Final Fantasy XIII", folder: "LIGHTNING RETURNS FINAL FANTASY XIII" },
  };

  // what the Settings drawer gets on a game Apply has been through, on a PC
  // Auto calls High. XIII and XIII-2 share NovaFix's rows plus the launcher's
  // voices; LR's look rows come from its two add-ons' inis
  const XIII = [
    {"section": "Display", "key": "GraphicsSource", "label": "Graphics Source", "kind": "choice", "choices": ["This Patcher", "The Game's Launcher"], "choiceLabels": ["This Patcher", "The Game's Launcher"], "min": 0, "max": 0, "note": "Whether this patcher or the game's launcher sets resolution, shadows and anti-aliasing.", "file": "novafix", "warn": {}, "value": null},
    {"section": "Display", "key": "Monitor", "label": "Monitor", "kind": "choice", "choices": ["Automatic", "1", "2", "3"], "choiceLabels": ["Automatic", "1", "2", "3"], "min": 0, "max": 0, "note": "Which screen the game opens on.", "file": "novafix", "warn": {}, "value": null},
    {"section": "Display", "key": "DisplayMode", "label": "Window Mode", "kind": "choice", "choices": ["Windowed", "Borderless", "Borderless Fullscreen"], "choiceLabels": ["Windowed", "Borderless", "Borderless Fullscreen"], "min": 0, "max": 0, "note": "", "file": "novafix", "warn": {}, "value": null},
    {"section": "Display", "key": "Resolution", "label": "Resolution", "kind": "choice", "choices": ["1280x720", "1600x900", "1920x1080", "2560x1440", "3440x1440", "3840x2160"], "choiceLabels": ["1280x720", "1600x900", "1920x1080", "2560x1440", "3440x1440", "3840x2160"], "min": 0, "max": 0, "note": "Not used in Borderless Fullscreen, which always runs at your desktop resolution.", "file": "novafix", "warn": {}, "value": null},
    {"section": "Display", "key": "RefreshRate", "label": "Refresh Rate", "kind": "choice", "choices": ["Automatic", "60", "120", "144", "240"], "choiceLabels": ["Automatic", "60", "120", "144", "240"], "min": 24, "max": 1000, "note": "Automatic uses your monitor's current refresh rate.", "file": "novafix", "warn": {}, "value": null},
    {"section": "Performance", "key": "VSync", "label": "VSync", "kind": "choice", "choices": ["Off", "On", "On, Double Buffered"], "choiceLabels": ["Off", "On", "On, Double Buffered"], "min": 0, "max": 0, "note": "Stops screen tearing. Double Buffered feels quicker but stutters more if FPS dips.", "file": "novafix", "warn": {}, "value": null},
    {"section": "Performance", "key": "FrameRateLimit", "label": "Frame Rate", "kind": "choice", "choices": ["Unlimited", "30", "60", "120", "144", "240"], "choiceLabels": ["Unlimited", "30", "60", "120", "144", "240"], "min": 15, "max": 1000, "note": "Caps the frame rate. With VSync on, your refresh rate caps it as well.", "file": "novafix", "warn": {}, "value": null},
    {"section": "Performance", "key": "D3D9Backend", "label": "Renderer", "kind": "choice", "choices": ["Automatic", "System", "LocalDXVK"], "choiceLabels": ["Automatic", "Windows D3D9", "DXVK"], "min": 0, "max": 0, "note": "Automatic suits most PCs and is the only one that runs the Fabula-Lous Shader.", "file": "novafix", "warn": {"System": "Windows D3D9 leaves the Fabula-Lous Shader off.", "LocalDXVK": "DXVK needs a 32-bit dxvk.dll you've added beside NovaFix's d3d9.dll, and leaves the Fabula-Lous Shader off."}, "value": null},
    {"section": "Performance", "key": "ShowFpsCounter", "label": "FPS Counter", "kind": "toggle", "choices": ["On", "Off"], "choiceLabels": ["On", "Off"], "min": 0, "max": 0, "note": "Shows your frame rate on screen while you play.", "file": "novafix", "warn": {}, "value": null},
    {"section": "Quality", "key": "GraphicsPreset", "label": "Graphics Preset", "kind": "preset", "choices": ["Auto", "Low", "Medium", "High"], "choiceLabels": ["Auto", "Low", "Medium", "High"], "min": 0, "max": 0, "note": "Sets the rows below together. Auto picks for your PC; change any row and it's Custom.", "file": "novafix", "warn": {}, "presets": {"Low": {"ShadowResolution": "1024", "MSAA": "2", "AnisotropicFiltering": "4"}, "Medium": {"ShadowResolution": "2048", "MSAA": "2", "AnisotropicFiltering": "8"}, "High": {"ShadowResolution": "4096", "MSAA": "4", "AnisotropicFiltering": "16"}, "Auto": {"ShadowResolution": "4096", "MSAA": "4", "AnisotropicFiltering": "16"}}, "defaults": {"ShadowResolution": "4096", "MSAA": "4", "AnisotropicFiltering": "16"}, "value": "Auto", "autoTier": "High"},
    {"section": "Quality", "key": "ShadowResolution", "label": "Shadow Quality", "kind": "choice", "choices": ["512", "1024", "2048", "4096", "8192"], "choiceLabels": ["Low (512)", "Medium (1024)", "High (2048)", "Very High (4096)", "Extreme (8192)"], "min": 0, "max": 0, "note": "Sharper shadows the higher you go. Extreme costs the most.", "file": "novafix", "warn": {}, "value": null},
    {"section": "Quality", "key": "MSAA", "label": "Anti-Aliasing", "kind": "choice", "choices": ["2", "4", "8", "16"], "choiceLabels": ["2x", "4x", "8x", "16x"], "min": 0, "max": 0, "note": "Smooths edges. With the Fabula-Lous Shader on, 2x looks close to 4x and runs faster.", "file": "novafix", "warn": {}, "value": null},
    {"section": "Quality", "key": "AnisotropicFiltering", "label": "Anisotropic Filtering", "kind": "choice", "choices": ["0", "2", "4", "8", "16"], "choiceLabels": ["Off", "2x", "4x", "8x", "16x"], "min": 0, "max": 0, "note": "Keeps textures sharp at a distance and at an angle. Costs almost nothing.", "file": "novafix", "warn": {}, "value": null},
    {"section": "Language", "key": "Voices", "label": "Voices", "kind": "choice", "choices": ["English", "Japanese"], "choiceLabels": ["English", "Japanese"], "min": 0, "max": 0, "note": "The language the characters speak. The game's launcher used to ask, now it's set here.", "file": "launcher", "value": "English", "unavailable": "", "warn": {}}
  ];
  const LR = [
    {"section": "Performance", "key": "D3D9Backend", "label": "Renderer", "kind": "choice", "choices": ["Automatic", "System", "LocalDXVK"], "choiceLabels": ["Automatic", "Windows D3D9", "DXVK"], "min": 0, "max": 0, "note": "Automatic suits most PCs and is the only one that runs the Fabula-Lous Shader.", "file": "novafix", "warn": {"System": "Windows D3D9 leaves the Fabula-Lous Shader off.", "LocalDXVK": "DXVK needs a 32-bit dxvk.dll you've added beside NovaFix's d3d9.dll, and leaves the Fabula-Lous Shader off."}, "value": null},
    {"section": "Performance", "key": "ShowFpsCounter", "label": "FPS Counter", "kind": "toggle", "choices": ["On", "Off"], "choiceLabels": ["On", "Off"], "min": 0, "max": 0, "note": "Shows your frame rate on screen while you play.", "file": "novafix", "warn": {}, "value": null},
    {"section": "Quality", "key": "GraphicsPreset", "label": "Graphics Preset", "kind": "preset", "choices": ["Auto", "Low", "Medium", "High"], "choiceLabels": ["Auto", "Low", "Medium", "High"], "min": 0, "max": 0, "note": "Sets the rows below together. Auto picks for your PC; change any row and it's Custom.", "file": "lrshadows", "warn": {}, "presets": {"Low": {"MapSize": "1024", "AmbientOcclusion": "Off"}, "Medium": {"MapSize": "2048", "AmbientOcclusion": "Off"}, "High": {"MapSize": "2048", "AmbientOcclusion": "On"}, "Auto": {"MapSize": "2048", "AmbientOcclusion": "On"}}, "defaults": {"MapSize": "2048", "AmbientOcclusion": "On"}, "value": "Auto", "autoTier": "High"},
    {"section": "Quality", "key": "MapSize", "label": "Shadow Quality", "kind": "choice", "choices": ["1024", "2048", "4096"], "choiceLabels": ["Game's Own", "High", "Extreme"], "min": 0, "max": 0, "note": "Sharper sun shadows the higher you go. Takes effect next launch.", "file": "lrshadows", "warn": {"4096": "Extreme draws four times High's shadow pixels. A card without the memory for it stays on High."}, "value": null},
    {"section": "Quality", "key": "AmbientOcclusion", "label": "Ambient Occlusion", "kind": "choice", "choices": ["On", "Off"], "choiceLabels": ["On", "Off"], "min": 0, "max": 0, "note": "Soft shadows in corners and where things meet the ground. Takes effect mid game.", "file": "lrao", "warn": {}, "value": null}
  ];
  const SETTINGS = { "ff13": XIII, "ff13-2": XIII, "lr": LR };

  const NO = what => ({ ok: false, started: false, error: `The web demo can't ${what}, but the app can.` });
  // a beat, so Scanning and Reading show for as long as they would on a real disk
  const later = (value, ms = 350) => new Promise(answer => setTimeout(() => answer(value), ms));
  // a fresh copy per read, since the drawer keeps what it's handed
  const copy = value => JSON.parse(JSON.stringify(value));

  const api = {
    // no `applied`, so the rows keep whatever the simulated Apply marked done
    scan: id => later(GAMES[id]
      ? { ok: true, found: true, path: STEAM + GAMES[id].folder, source: "steam", held: {}, error: null }
      : { ok: true, found: false, error: "Not found" }),
    novafix_settings: id => later({ ok: true, settings: copy(SETTINGS[id] || []) }, 120),
    save_novafix_settings: () => later(NO("save settings"), 250),
    // Installed starts empty: the demo's Apply only pretends, so nothing it
    // "put in" is there to list or remove
    list_addons: () => later({ ok: true, mods: [], parts: {} }, 120),
    install_addon: () => later(NO("install mods")),
    pick_file: () => later(NO("open your files"), 0),
    pick_folder: () => later(NO("open your files"), 0),
    open_pages: urls => urls.forEach(url => window.open(url, "_blank", "noopener")),
    vanilla_survey: id => later(GAMES[id] ? { ok: true, name: GAMES[id].name, screenshots: 0 }
                                          : { ok: false, error: "couldn't find the game" }),
    back_to_vanilla: () => later(NO("put a game back to vanilla"), 600),
    launch_game: () => later({ ok: false, error: "The web demo can't start the game, but the app can." }, 0),
  };
  window.pywebview = { api };

  // web/ holds WebP copies of the three arts at about a fifth of the PNGs, and
  // the app never sees them: the spec bundles all of assets/ and none of web/.
  // the other games' art and clips aren't fetched up front either (preloadArt),
  // they come down once that game's pointed at or tabbed to
  let games = [];
  const warmed = new Set();
  window.DEMO = {
    media(m){
      games = m.games;
      games.forEach(g => { if (g.art) g.art = g.art.replace(/^\.\.\/assets\/(art_\w+)\.png$/, "../web/$1.webp"); });
    },
  };
  const warm = e => {
    const li = e.target.closest && e.target.closest("#games [data-id]");
    const g = li && games.find(x => x.id === li.dataset.id);
    if (!g || warmed.has(g.id)) return;
    warmed.add(g.id);
    [g.art, g.cutPoster, g.cutRest].forEach(src => { if (src) new Image().src = src; });
  };
  ["pointerover", "focusin"].forEach(ev => addEventListener(ev, warm, true));

  // a drop's answer comes from shell.py, so with no shell the drawer would sit
  // on "Reading" for the whole 8s timeout
  addEventListener("drop", e => {
    if (!e.dataTransfer || !e.dataTransfer.files.length) return;
    setTimeout(() => window.__patch && window.__patch.receive({
      type: "dropped", paths: [], error: "The web demo can't install mods, but in the app dropping it here puts it in.",
    }), 400);
  }, true);
})();
