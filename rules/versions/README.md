# rules/versions: new versions of rules that are already registered

A file here is NOT a seed. A seed (`rules/seed/`) is version 1 and registers into an empty store; the seed tests register
every file of that folder alone. A file here is version 2 or later: its `parent` is the hash of the version it replaces, so the
tool refuses it until that version is registered (`python scripts/rule_loop.py register FILE`).

`opening_drive@inverse.json` is version 2 of the fade arm of the opening-drive shadow arms
(`docs/research/opening-drive-arms-preregistration-2026-11-22.md`). It has the same blocks as version 1, registered on
19 Nov 2026; it exists so that the fade arm, the control and the ADX arm are registered together under ONE freeze.
Nothing here is registered by the repository. The operator registers it.
