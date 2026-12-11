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

<table>
<tr>
<td width="50%" valign="top">

### 🧵 Pick a spool, not a profile
Every spool is in the filament list, with the grams left. Run low and you see it before the print fails.

</td>
<td width="50%" valign="top">

### 🎯 Tune once, print everywhere
Flow, pressure advance, temperatures and retraction live in Spoolman. Change them in OrcaSlicer and every spool of that filament gets them.

</td>
</tr>
<tr>
<td valign="top">

### ⚖️ Prints book to the right spool
On Klipper, the printer deducts exactly what it printed. On any other printer, the slicer's estimate is booked when you export or send the G-code.

</td>
<td valign="top">

### 🔄 Always current
New spools appear, empty ones go, the grams update. No restarts.

</td>
</tr>
<tr>
<td valign="top">

### 🖥️ Spoolman inside OrcaSlicer
A Spoolman tab right next to Prepare and Preview.

</td>
<td valign="top">

### 🔒 Safe by design
Nobody with access to your Spoolman can slip G-code into your prints.

</td>
</tr>
</table>

**Also:** retraction, z-hop and wipe per filament · new filaments start from the closest OrcaSlicer system profile · shared settings across colours · Orca cloud sync · your own presets are never touched.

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
| Spoolman's UI inside OrcaSlicer | ✅ | ? | ⚠️ own manager | ❌ | ❌ |
| Starts from the closest system profile | ✅ | ? | ? | ? | ❌ |
| Shared settings across filaments | ✅ | ? | ? | ? | ❌ |
| Leaves your process presets alone | ✅ | ? | ? | ❌ duplicates them | ✅ |
| Spoolman data can't add G-code to prints | ✅ | ❌ | ? | ? | ? |
| Books what was actually printed (Klipper) | ✅ | ✅ | ❌ | ❌ | ❌ |
| Books the slicer's estimate (any printer) | ✅ | ? | ✅ | ✅ asks | ❌ |

✅ yes · ⚠️ partly · ❌ no · ? not checked

What we don't do (yet): warn when a print needs more than the spool has left.

## Get started

**Requirements:** OrcaSlicer **2.5** or newer, and a Spoolman server your
computer can reach. For every feature, use an **OrcaSlicer 2.6 nightly
build** (see below).

1. Download [`spoolman_for_orcaslicer.py`](https://github.com/Igloczek/spoolman-for-orcaslicer/releases/latest/download/spoolman_for_orcaslicer.py)
   from the [latest release](https://github.com/Igloczek/spoolman-for-orcaslicer/releases/latest).
2. In OrcaSlicer, open **Plugins**, install a plugin from a file, pick the
   file and enable it.
3. The settings window opens. Enter your Spoolman address (e.g.
   `http://192.168.1.50:7912`), click **Test connection**, then
   **Save and sync**.
4. Allow network access to Spoolman, and access to OrcaSlicer's tools, when
   OrcaSlicer asks.

<img src="assets/screenshots/settings.png" alt="The plugin's settings window" width="480">

### OrcaSlicer 2.5 vs 2.6 nightly

| | 2.5 | 2.6 nightly |
|---|:-:|:-:|
| Spool presets with grams, settings sync, booking prints | ✅ | ✅ |
| New, changed and renamed presets without a restart | ❌ restart after a sync | ✅ |
| Grams in the names kept current while OrcaSlicer runs | ❌ updated at startup | ✅ |
| Spoolman tab | ❌ | ✅ |

> **Status: 0.x, a preview.** Everything above works on today's 2.6 nightly.
> Version 1.0.0 comes once OrcaSlicer 2.6 is released and every feature is
> tested on it.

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

In the print settings, open **Others > Slicing Pipeline Plugin** and choose
**Set active Spoolman spool**. Then pick how in **Spoolman Settings**:

| | How | Best for |
|---|---|---|
| **Printer measures it** (default) | Each sliced file sets the spool (`SET_ACTIVE_SPOOL ID=<spool>`) and Moonraker deducts what was really printed. A cancelled print costs only what it used. | Klipper / Moonraker |
| **Slicer's estimate** | When you export or send the G-code, the weight OrcaSlicer calculated is deducted from each spool. The same G-code exported and then sent is booked once. | Bambu, Prusa and any other printer |
| **Don't book** | Nothing is deducted. | |

For **Printer measures it**, Klipper needs the `SET_ACTIVE_SPOOL` macro from the
[Moonraker Spoolman docs](https://moonraker.readthedocs.io/en/latest/configuration/#spoolman):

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

The command is set after the filament start G-code and after every tool
change. Another firmware? Change the command in the settings; `{id}` becomes
the spool id. If Spoolman can't be reached, the G-code is exported unchanged.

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

The plugin is the package in `src/spoolman_for_orcaslicer/`. OrcaSlicer
installs a plugin as a single file, so `scripts/build.py` bundles the package
into `dist/spoolman_for_orcaslicer.py`, and every release ships that file.

```sh
scripts/verify          # lint, tests, build, and the tests again against the built file
python3 dev/install.py  # build and copy the plugin into OrcaSlicer's plugin folder
```

Only `orca_host`, `app` and `plugin` use OrcaSlicer's API; the rest is plain
Python, tested in `tests/` without OrcaSlicer. See
[CONTRIBUTING.md](CONTRIBUTING.md).

## Credits and license

[MIT](LICENSE). By Bartek Igielski. It started from Pablo Saura's
orcaslicer-spoolman-filaments.
