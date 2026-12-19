# pytuneslib: repository conventions

General-purpose library to read and write iTunes libraries (`.itl` and XML). It must work for anyone's library:
no paths, names or settings of a particular user. Binary format: `docs/FORMAT.md` and `docs/KNOWLEDGE.md`.

- Never write to a live library: work on copies. `samples/` and `out/` are ignored by git.
- `ItlDocument` keeps every byte that was not edited; any change to it comes with a test that checks so.
- Python 3.10+, no new runtime dependencies without discussion, LF line endings.
- Code and docs in English; `README.es.md` is the Spanish translation of `README.md` and changes with it.
- Tests: `python -m pytest -q`. Those that need a real library are skipped without `samples/iTunes Library.itl`.
- Public changes go to `CHANGELOG.md`. The version is in `pyproject.toml` and `src/pytuneslib/__init__.py`;
  pushing the tag `vX.Y.Z` from `main` uploads it to PyPI and creates the GitHub release.
