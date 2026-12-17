# Changelog

All notable changes to openmodels-hub are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-17

### Added

- Package skeleton: the `openmodels_hub` package registers a `store` command with the `openmodels` command
  line through the `openmodels.cli` entry-point group.
- Store catalog format `openmodels-store/1` (`openmodels-store.json`): JSON Schema shipped in the package
  (`openmodels_hub.catalog.catalog_schema()`) and published with the docs, and the "Model store catalog" docs
  page.
- `openmodels pull REF`, `openmodels search` and `openmodels store add/list/update/remove`, and
  `openmodels_hub.load(REF)`. References name their source: `gh:owner/repo/model` (or
  `github.com/owner/repo/model`) with `:tag`, `@version` or `@sha256:<fingerprint>`; `--store ALIAS` takes a
  model name. Pulling from a store that wasn't added records it.
- Every file is checked before anything is built from it: download size, size and fingerprint against the
  catalog, then `openmodels.inspect` (unknown classes, refused functions, pickle). Loading reruns the file's
  verification rows. Files are cached by fingerprint and checked again on each use.
- Private GitHub stores: with a token (`GITHUB_TOKEN`, `GH_TOKEN` or `gh auth login`), stores are read through
  the GitHub API, release assets included. The token is sent only to `api.github.com`, never past a redirect.
- `openmodels store index [DIR]` builds a store's `openmodels-store.json` from `store.toml` and the files in
  `models/<name>/<version>/` (and release assets listed in `store.toml`), reading each with openmodels without
  loading it; files with problems are refused. Deterministic output; versions keep their first `published`
  date. `--check` fails when the catalog is out of date (for CI), `--verify` reruns verification rows.
- Runtime dependencies: `jsonschema`, `httpx`, `platformdirs`, `packaging`.
