# 0.x releases are normal releases, not pre-releases

**Decision:** every release, 0.x included, is a normal GitHub release marked Latest. The release workflow never passes `--prerelease`.

**Why:** the maintainer, 2026-12-11 (PR #2): "the 0.x is enough to say this isn't ready". A pre-release hides the plugin from the repository's Latest release and breaks the `releases/latest/download/spoolman_for_orcaslicer.py` link the README uses.
