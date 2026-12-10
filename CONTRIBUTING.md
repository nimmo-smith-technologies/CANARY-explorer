<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited -->
# Contributing to CANARY-explorer

Contributions are welcome: code, documentation, and clearly written issues.

## Licence of contributions

A contribution is released under `AGPL-3.0-or-later`, the licence of this repository (see [LICENSING.md](LICENSING.md)). The
contributor keeps the copyright in it.

## Signing off (DCO)

Commits are signed off under the Developer Certificate of Origin (<https://developercertificate.org>), which confirms that the
contribution can be submitted under the project's licence. `git commit -s` adds the `Signed-off-by` line:

```
git commit -s -m "Describe the change"
```

Use a real name and a working email address.

## Files

- Every new file carries the SPDX header shown in [LICENSING.md](LICENSING.md), in the file's own comment syntax.
- The files listed in [SYNC.md](SYNC.md) come from the CANARY repository and are changed there first, not here.
- Commit messages, issues and documentation are impersonal and factual: they state what happens, without "I", "we" or "you".
- Python in `src/canary_explorer/` that the web edition runs in the browser (`web/api.py`, `service.py`, `reconstruct.py`, `png.py`) uses only the
  standard library, numpy and scipy.

## Tests

`python -m unittest discover tests` runs the unit tests. The web edition also has a browser check, `tests/browser/web_edition.cjs`; its header
gives the command.
