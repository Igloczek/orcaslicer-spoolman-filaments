<img src="assets/icon.png" alt="" width="96" align="right">

# Spoolman Filaments for OrcaSlicer

An OrcaSlicer plugin that keeps one filament profile per
[Spoolman](https://github.com/Donkie/Spoolman) filament, in sync both ways.

- **One profile per filament, not per spool.** Ten spools of the same PLA give
  you one profile, `SUNLU PLA Matte white [Spoolman 3]`.
- **Share a profile when you want to.** Give several Spoolman filaments the
  same **Orca: Profile** value (e.g. `JAYO PLA+` on all ten JAYO colours) and
  they get one profile, `JAYO PLA+ [Spoolman]`, instead of ten. Leave it
  empty for a profile of its own. How you group is up to you.
- **Good defaults.** Each profile starts from the closest OrcaSlicer system
  profile: same vendor, material and modifiers ("Matte", "PRO", "Silk"…) when
  one exists, preferring variants tuned for your current printer, and
  `Generic <material>` otherwise. Material names like `Flexible (TPU)` map to
  `TPU`.
- **Spoolman is the source of truth.** Vendor, material, colour, density,
  diameter, price and temperatures come from Spoolman, plus any of the
  `orca_<setting>` extra fields the plugin adds to Spoolman filaments (flow
  ratio, max volumetric speed, pressure advance, plate temperatures,
  retraction, fan speeds, notes…).
- **Edits go back to Spoolman.** Saving one of these profiles in OrcaSlicer
  writes the changed settings to that filament's extra fields in Spoolman.
- **Printer lanes pick the right profile.** Each profile carries
  `filament_id = SPOOLMAN_<filament id>`. When OrcaSlicer syncs filaments from
  a Moonraker printer whose lanes report Spoolman spools (e.g. AFC), it selects
  the matching profile per lane. That part is done by OrcaSlicer itself and
  needs a build with Spoolman lane matching (see [Lane matching](#lane-matching)).
- **Prints update the right spool.** Optionally, every sliced G-code gets
  `SET_ACTIVE_SPOOL ID=<spool>` for the spool of each Spoolman filament it
  uses, so Moonraker books the used filament to that spool. You pick the
  filament profile; the plugin picks the spool (see
  [Active spool](#active-spool)).
- **Orca cloud aware.** When you're logged in to an Orca account, new
  profiles are uploaded, updates are pushed, and profiles whose filament runs
  out are deleted from the cloud too.

## Requirements

- OrcaSlicer 2.5 or newer, with plugin support.
- A Spoolman server reachable from the computer running OrcaSlicer.

## Install

1. Download [`spoolman_filaments.py`](spoolman_filaments.py).
2. In OrcaSlicer, open **Plugins**, choose to install a plugin from a file,
   and pick `spoolman_filaments.py`. Enable it.
3. The settings window opens on first start. Enter your Spoolman address
   (e.g. `http://192.168.1.50:7912`), check **Test connection**, then
   **Save and sync**.
4. Allow network access to your Spoolman host when OrcaSlicer asks.
5. New, changed and removed profiles are applied to the running OrcaSlicer
   (allow the plugin to use OrcaSlicer's tools when asked). That needs an
   OrcaSlicer build newer than 2.5.3 (a nightly build for now); on 2.5.3,
   restart OrcaSlicer when the sync report asks you to. The settings window
   says which case you're in.

## Use

- **Sync Spoolman Filaments** (plugin action) syncs on demand. With
  **Sync when OrcaSlicer starts** on, it also runs a few seconds after
  OrcaSlicer opens. It only shows a report when something changed or failed.
- Edit and save a `[Spoolman N]` profile as usual; the changed settings are
  written to Spoolman within a second. If Spoolman can't be reached, the next
  sync retries.
- **Spoolman Filaments Settings** reopens the settings window.

Settings that have no `orca_<setting>` field in Spoolman stay as edited in the
profile and are never overwritten by a sync.

## Shared profiles

The plugin adds an **Orca: Profile** text field to Spoolman filaments.
Filaments with the same value share one profile named `<value> [Spoolman]`:

- It is built from the member with the lowest filament id (vendor,
  material, temperatures, `orca_<setting>` fields).
- Saving it in OrcaSlicer writes the changed settings to every member, so
  they stay alike.
- For the active spool, the spools of all members count; the one whose
  colour matches the filament colour of the slot in OrcaSlicer wins, else the
  most recently used one.
- Clearing the field gives a filament its own profile again; a shared profile
  nobody uses any more is deleted.

## Active spool

With **Set the active Spoolman spool in sliced G-code** on (the default) and
**Spoolman active spool** selected in the print settings under **Others >
Slicing Pipeline Plugin**, the plugin adds this after the filament start
G-code and after every tool change, for each `[Spoolman N]` profile in the
print:

```gcode
; >>> spoolman active spool
SET_ACTIVE_SPOOL ID=42
; <<< spoolman active spool
```

The spool picked for that filament slot in the **Spools** panel (below) is used
while the slot still holds that spool's profile. Otherwise the spool is
chosen from the filament's non-archived spools in Spoolman:

1. Spools with filament left (or no weight recorded) come first; empty ones
   only when nothing else is left.
2. The most recently used one wins: it is the one on the printer.
3. If none has been used yet, the one with the least filament left wins, so
   opened spools get finished before new ones.

Profiles that aren't Spoolman profiles are left alone, and if Spoolman can't
be reached the G-code is exported unchanged. The command can be changed in
the settings (`{id}` becomes the spool id), e.g. for a printer that uses a
different macro.

### Spools panel

The **Spools** panel docks under the sidebar in Prepare and Preview (it opens
at startup; File > Plugins > Spoolman Filaments > Spools brings it back). It
lists the non-archived spools like Mainsail's spool picker: colour, id, vendor, name,
material, profile, last used and weight left, most recently used first, with
a search box. Clicking a spool:

1. selects its profile in the filament slot (with several slots, pick the
   slot at the top first),
2. sets the slot's colour to the spool's, which matters for a shared profile,
3. pins the spool to the slot, so the G-code names that spool instead of a
   guess. The picker marks the pinned spool with `● slot N`.

Steps 1 and 2 need an OrcaSlicer build with plugin preset commands (newer
than 2.5.3); on 2.5.3 the spool is pinned and you select the profile yourself.
OrcaSlicer runs those commands only for plugin code the user started, so
after each start of OrcaSlicer run **Spools** once from File > Plugins before
the panel can switch the slot; until then a click only pins the spool.

Klipper needs the `SET_ACTIVE_SPOOL` macro from the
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

## How a profile is built

Lowest to highest precedence:

1. The chosen OrcaSlicer system profile, copied in full. The profile is
   standalone (it doesn't inherit), because OrcaSlicer only keeps a
   profile's own `filament_id` when it has no parent.
2. Spoolman filament fields: vendor, material, colour, density, diameter,
   price ÷ weight → cost, extruder temperature, bed temperature (all plates).
3. Spoolman `orca_<setting>` extra fields.
4. Edits saved in OrcaSlicer (and then written to Spoolman).

Profiles are named `<vendor> <filament name> [Spoolman <id>]`. An `@` in a
name is replaced, because OrcaSlicer would otherwise limit the profile to the
printer named after it.

## Lane matching

OrcaSlicer's Moonraker filament sync only reads each lane's material, so on
its own it picks the generic profile for that material. Spoolman lane
matching makes it look up the lane's `spool_id` through Moonraker's Spoolman
proxy and use the compatible profile with `filament_id SPOOLMAN_<filament
id>`. Without it, the plugin still keeps your profiles in sync; you pick them
per lane yourself.

## Coming from PipSpool

The plugin uses the same `orca_<setting>` Spoolman field keys as
[PipSpool](https://github.com/Gadonk/pipspool-orcaslicer), so the settings
PipSpool stored in Spoolman carry over. Disable PipSpool first, and delete its
`(#N) … - PipSpool` profiles inside OrcaSlicer so the Orca cloud deletes them
too. The two would otherwise both write profiles from the same Spoolman data.

## Development

```sh
python3 -m unittest discover -s tests   # sync logic, no OrcaSlicer needed
python3 dev/install.py                  # copy the plugin into OrcaSlicer's plugin folder
```

`spoolman_filaments.py` is the whole plugin. Everything above the "OrcaSlicer
glue" section is plain Python and tested in `tests/`.

## License

[MIT](LICENSE)
