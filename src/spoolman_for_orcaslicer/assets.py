"""Files shipped with the plugin. The build inlines them, so the single-file plugin needs none."""

from importlib.resources import files


def asset(name: str) -> str:
    return files(__package__).joinpath("assets", name).read_text(encoding="utf-8").rstrip("\n")
