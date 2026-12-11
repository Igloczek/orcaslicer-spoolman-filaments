<p align="center">
  <img src="assets/icon.png" alt="Spoolman for OrcaSlicer" width="160">
</p>

<h1 align="center">Spoolman for OrcaSlicer</h1>

<p align="center">
  <b>Your real spools, right in OrcaSlicer's filament list. With the grams left.</b>
</p>

Pick `JAYO PLA+ Black · 550 g` in the sidebar and OrcaSlicer prints with that
spool's tuned settings, and Moonraker books the filament to that spool. No
copying flow ratios between apps, no guessing which roll is on the printer,
no "how much is left on this one?".

<p align="center">
  <img src="assets/screenshots/filament-list.png" alt="OrcaSlicer's filament list showing every Spoolman spool with the grams left" width="440">
</p>

<p align="center"><i>Every spool you own, with what's left on it, one click away.</i></p>

## Why you'll like it

- **Choose a spool, not a profile.** Every spool in
  [Spoolman](https://github.com/Donkie/Spoolman) becomes a filament preset
  named after it, with the filament left. Run low and the name tells you
  before the print fails.
- **Tune once, use everywhere.** Flow ratio, pressure advance, temperatures,
  max volumetric speed, retraction, z-hop, wipe, fans and more are stored on
  the filament in Spoolman. Save a change in OrcaSlicer and it goes back to
  Spoolman. Every spool of that filament gets it, on every computer.
- **Retraction travels with the filament.** Switch from PLA to PETG and the
  PETG spool brings its own retraction, z-hop and wipe. An empty field means
  "no override", so your printer profile still applies.
- **Prints book to the right spool.** Each sliced file gets
  `SET_ACTIVE_SPOOL ID=<spool>`, so Klipper/Moonraker deducts exactly what
  was printed from the spool you picked.
- **Always current, no restarts.** New spools appear, empty ones disappear
  and the grams in the names update while OrcaSlicer runs. Your filament
  slots follow a renamed preset.
- **Spoolman inside OrcaSlicer.** A Spoolman tab next to Prepare, Preview
  and Device opens Spoolman's own web UI. Add a spool, change a filament, and
  it's in the filament list at the next sync.
- **Sensible starting point.** A new filament starts from the closest
  OrcaSlicer system profile: same brand and material ("Matte", "PRO",
  "Silk"…), tuned for your printer when there is one, `Generic <material>`
  otherwise.
- **Share settings across colours.** Give ten JAYO PLA+ colours the same
  **Orca: Profile** value in Spoolman and they share one set of settings.
- **Safe by design.** Only the settings listed by the plugin are read from
  Spoolman. Nobody with access to your Spoolman can slip G-code into your
  prints. Presets you made yourself are never touched.
- **Orca cloud aware.** Logged in to an Orca account? Spool presets are
  uploaded, updated and deleted there too.

<img src="assets/screenshots/spoolman-tab.png" alt="Spoolman's spool list in a tab inside OrcaSlicer">

## How it compares

There are a few ways to get Spoolman into OrcaSlicer. Here is how they stack
up, as of December 2026:

| | **Spoolman for OrcaSlicer** | [PipSpool](https://github.com/Gadonk/pipspool-orcaslicer) | [Spooler](https://github.com/bloodf/spooler) | [Spoolman Bridge](https://github.com/zaosoula/orcaslicer-plugin-spoolman) | [spoolman2slicer](https://github.com/bofh69/spoolman2slicer) |
|---|:-:|:-:|:-:|:-:|:-:|
| Runs inside OrcaSlicer | ✅ | ✅ | ✅ | ✅ | ❌ CLI |
| One preset per spool | ✅ | ✅ | ❌ per filament | ✅ | ❌ templates |
| Grams left in the filament list | ✅ | ❌ | ❌ | ❌ | ❌ |
| Edits in OrcaSlicer saved to Spoolman | ✅ | ✅ | ? | ❌ | ❌ |
| New and renamed presets without a restart | ✅ | ⚠️ partial | ✅ | ❌ | ❌ |
| Sets the active spool in the G-code | ✅ | ✅ | ❌ | ❌ | ❌ |
| Spoolman's UI inside OrcaSlicer | ✅ | ? | ⚠️ own manager | ❌ | ❌ |
| Starts from the closest system profile | ✅ | ? | ? | ? | ❌ |
| Shared settings across filaments | ✅ | ? | ? | ? | ❌ |
| Leaves your process presets alone | ✅ | ? | ? | ❌ duplicates them | ✅ |
| Spoolman data can't add G-code to prints | ✅ | ❌ | ? | ? | ? |
| Deducts usage from OrcaSlicer itself | ❌ via Moonraker | ? | ✅ | ✅ asks | ❌ |

✅ yes · ⚠️ partly · ❌ no · ? not checked

What we don't do (yet): deduct filament without Klipper/Moonraker, and warn
when a print needs more filament than the spool has left.

## Get started

You need OrcaSlicer 2.5 or newer with plugins, and a Spoolman server your
computer can reach.

1. Download [`spoolman_for_orcaslicer.py`](spoolman_for_orcaslicer.py).
2. In OrcaSlicer, open **Plugins**, install a plugin from a file, pick the
   file and enable it.
3. The settings window opens. Enter your Spoolman address (e.g.
   `http://192.168.1.50:7912`), click **Test connection**, then
   **Save and sync**.
4. Allow network access to Spoolman, and access to OrcaSlicer's tools, when
   OrcaSlicer asks.

<img src="assets/screenshots/settings.png" alt="The plugin's settings window" width="480">

Live updates (no restart) need an OrcaSlicer nightly build newer than 2.5.3.
On 2.5.3 the plugin works the same, but asks you to restart OrcaSlicer when
presets were added or removed.

## Everyday use

- Press **Space** (Speed Dial) and run **Sync Spoolman** once after starting
  OrcaSlicer. It syncs now and then every 5 minutes until OrcaSlicer closes,
  keeping the grams in the names current. With **Sync when OrcaSlicer
  starts** on, presets are also refreshed at startup.
- Pick spools in the sidebar's filament selector as you would any filament.
- Change a setting of a spool preset and save it. The change is in Spoolman
  within a second.
- **Spoolman Settings** (Speed Dial or Plugins) reopens the settings window.

### Booking prints to spools

1. In the print settings, open **Others > Slicing Pipeline Plugin** and
   choose **Set active Spoolman spool**.
2. Add the `SET_ACTIVE_SPOOL` macro from the
   [Moonraker Spoolman docs](https://moonraker.readthedocs.io/en/latest/configuration/#spoolman)
   to Klipper:

```ini
[gcode_macro SET_ACTIVE_SPOOL]
gcode:
  {% if params.ID %}
    {% set id = params.ID|int %}
    {action_call_remote_method("spoolman_set_active_spool", spool_id=id)}
  {% else %}
    {action_respond_info("Parameter 'ID' is required")}
  {% endif %}
```

Each sliced file then sets the spool after the filament start G-code and
after every tool change. If Spoolman can't be reached, the G-code is
exported unchanged. Another printer firmware? Change the command in the
settings; `{id}` becomes the spool id.

## Details

<details>
<summary>Which settings come from Spoolman</summary>

From Spoolman's own fields: vendor, material, colour, density, diameter,
cost (price ÷ weight), nozzle and bed temperature.

From extra fields the plugin adds to Spoolman filaments (all named
`Orca: …`): flow ratio, max volumetric speed, pressure advance, nozzle and
plate temperatures per plate type, fan speeds, notes, and the whole
retraction group: length, speed, deretraction speed, travel threshold,
retract on layer change, extra length on restart, wipe, wipe distance,
retract amount before wipe, z-hop height and type, lift above/below and
surfaces.

Settings without a Spoolman field stay as you edit them in OrcaSlicer and a
sync never overwrites them.

</details>

<details>
<summary>Preset names, and why the grams are rounded</summary>

Spool presets are named `<vendor> <material> <filament> · <grams> g`
with the grams rounded to 50 g, so a print renames a preset only once in a
while. Two spools that would get the same name (same filament, same grams
left) get their Spoolman id too: `JAYO PLA+ Grey #19 · 1100 g`. OrcaSlicer knows presets by name only, so a new name is a new preset:
the plugin loads it, moves the filament slots over and deletes the old one.
It can only do that from a sync you started, which is why **Sync Spoolman**
keeps running after you start it. The sync at startup never renames; it
tells you when names are out of date.

Prefer one preset per filament? Set **One preset per** to *Filament* and get
`SUNLU PLA Matte white` instead. Printer lanes that report a
Spoolman spool (e.g. AFC) can then pick the preset by its
`filament_id = SPOOLMAN_<filament id>` on OrcaSlicer builds with Spoolman
lane matching.

</details>

<details>
<summary>Shared settings</summary>

Filaments with the same **Orca: Profile** value in Spoolman share their
settings. Saving one of their presets writes the change to all of them. In
per-filament mode they share a single preset named after that value.
Clear the field to give a filament its own settings again.

</details>

<details>
<summary>Coming from PipSpool or the original plugin</summary>

The Spoolman field keys (`orca_<setting>`) are the same as PipSpool's, so
settings you stored with PipSpool carry over. Disable PipSpool and delete its
`(#N) … - PipSpool` presets inside OrcaSlicer first, so the two don't both
write presets from the same data.

Coming from Spoolman Filaments (this plugin's earlier name)? Install this
one, and it takes over your settings. Then disable the old one and switch
**Slicing Pipeline Plugin** to **Set active Spoolman spool**.

</details>

## Development

```sh
python3 -m unittest discover -s tests   # sync logic, no OrcaSlicer needed
python3 dev/install.py                  # copy the plugin into OrcaSlicer's plugin folder
```

`spoolman_for_orcaslicer.py` is the whole plugin. Everything above the
"OrcaSlicer glue" section is plain Python, tested in `tests/`.

## Credits and license

[MIT](LICENSE). By Bartek Igielski. It started from Pablo Saura's
orcaslicer-spoolman-filaments.
