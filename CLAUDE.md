# CLAUDE.md

Guidance for Claude Code in the `openmodels-hub` repository: the `openmodels-hub` Python package.

## Rules

- Commands plug into `openmodels` through the `openmodels.cli` entry-point group (`openmodels_hub.cli:register`);
  network code lives here, never in the core library.
- Downloaded model files are untrusted: check the fingerprint against the catalog and refuse unsafe files
  (pickle included) before anything is built.
- The store catalog format is `openmodels-store/1`: the schema in `openmodels_hub/schemas/` and
  `docs/stores.md` change together, and version 1 only gains optional fields.
- A GitHub token is sent only to `api.github.com` (`github.TOKEN_HOSTS`), never to other hosts and never past a
  redirect. Tests use the fake GitHub in `tests/helpers.py`; CI never touches the network.
- Never log request or response bodies sent to the Hub's inference.
- No secrets in git: no `.pem`, `.env`, keys or tokens. PyPI publishing uses trusted publishing.
- Commit messages: Conventional Commits, `type(scope): summary`, imperative, ≤ 72 chars, no period.

## Commands

```bash
poetry install
poetry run pytest
poetry run mypy openmodels_hub
poetry run black --check openmodels_hub tests
poetry run flake8 openmodels_hub tests
```
