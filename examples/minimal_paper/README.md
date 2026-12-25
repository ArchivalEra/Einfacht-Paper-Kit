# Minimal Paper Example

This directory shows **configuration schemas only** (no paper content, datasets, or copyrighted sources).

To bootstrap a real consumer workspace:

1. Copy `registry.json` to `papers/registry.json` (or run `python3 tools/new_paper.py 2027-my-paper --title "My Paper" --course "MyCourse"`).
2. Copy `paper.json` into `papers/<slug>/paper.json`.
3. Copy `../../reflect-local/paper_rules.example.json` to `reflect-local/paper_rules.json` and customize `stem`, `header_text`, and `blacklist`.
4. Copy `../../knobs.example.json` to `knobs.json` (keeping `"REFLECT_PARALLEL": false` as the safe default).
5. Install upstream [Einfacht](https://github.com/ArchivalEra/Einfacht) (`zreflect/`) and [Einfacht-Approver](https://github.com/PlumHelper/Einfacht-Approver) for out-of-band Ed25519 receipt signing.
