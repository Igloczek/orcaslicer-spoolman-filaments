"""Build the plugin and copy it into OrcaSlicer's local plugin folder (flatpak, native Linux or macOS).

OrcaSlicer loads it on its next start. Usage: python3 dev/install.py [orca-data-dir]
"""

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build  # noqa: E402

CANDIDATES = [
    Path.home() / ".var/app/com.orcaslicer.OrcaSlicer/config/OrcaSlicer",  # flatpak
    Path.home() / ".config/OrcaSlicer",  # native Linux
    Path.home() / "Library/Application Support/OrcaSlicer",  # macOS
]


def main() -> int:
    if len(sys.argv) > 1:
        data_dir = Path(sys.argv[1]).expanduser()
    else:
        data_dir = next((d for d in CANDIDATES if (d / "OrcaSlicer.conf").exists()), None)
        if data_dir is None:
            print("OrcaSlicer data folder not found; pass it as an argument.", file=sys.stderr)
            return 1
    plugin = build.build()
    target = data_dir / "orca_plugins" / plugin.name
    target.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(plugin, target / plugin.name)
    print(f"Installed {target / plugin.name}; restart OrcaSlicer.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
