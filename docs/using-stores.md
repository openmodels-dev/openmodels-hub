# Getting models from stores

A model store is a GitHub repository that publishes openmodels files, with a catalog
(`openmodels-store.json`) listing them. You need no account to read a public store.

## Pull a model

```bash
openmodels pull gh:acme/spectra-models/soil-oc            # the latest tag
openmodels pull gh:acme/spectra-models/soil-oc@1.2.0      # a version
openmodels pull gh:acme/spectra-models/soil-oc:stable     # another tag
openmodels pull gh:acme/spectra-models/soil-oc -o soil.json
```

Or in Python:

```python
import openmodels_hub

model = openmodels_hub.load("gh:acme/spectra-models/soil-oc@1.2.0")
model.predict(X)
```

The first pull from a store records it, as `openmodels store add` would, and prints who publishes it.

## Model references

A reference says where the model comes from:

| Reference | Meaning |
|---|---|
| `gh:acme/spectra-models/soil-oc` | Model `soil-oc` in the store `github.com/acme/spectra-models`. `gh:` is short for `github.com/`. |
| `github.com/acme/spectra-models/soil-oc` | The same reference, in full. The client always prints this form. |
| `…/soil-oc:stable` | The version the `stable` tag points to. Without a selector, `latest`. |
| `…/soil-oc@1.2.0` | Version `1.2.0`. |
| `…/soil-oc@sha256:88db…` | The version with this fingerprint: always exactly the same file. Use it to pin a model in scripts and deployments. |

The same reference works on any machine, so it can go in shared notebooks, scripts and docs.

## Stores you use often

```bash
openmodels store add gh:acme/spectra-models --name acme   # --name: a short alias
openmodels pull soil-oc:latest --store acme
openmodels search soil --task regression
openmodels store list
openmodels store update            # download the catalogs again
openmodels store remove acme
```

`search` looks through the catalogs of the stores you added, as last downloaded; `store update` refreshes them.
`pull` always reads the store's current catalog, and falls back to the cached one when offline.

Aliases are yours only: they work on the command line (`--store`) and in `load(..., store=...)`, but never
inside a reference.

## What `pull` checks

A model file from a store is untrusted until checked. Before anything is built from it, `pull`:

1. stops the download if it goes past the size in the catalog (and past 1 GiB in any case;
   `OPENMODELS_HUB_MAX_BYTES` changes that);
2. checks that the file's fingerprint is the one in the catalog;
3. runs `openmodels inspect` on it: unknown classes, refused functions and pickle are refused.

Then it loads the model to rerun the file's verification rows, when it has them (`--no-verify` skips that).
Files are cached by fingerprint, and checked again every time they're used.

A fingerprint proves the file is the one the catalog lists, not who wrote the catalog. Pull only from stores you
trust; the publisher is printed on every pull.

Models using third-party estimators need their classes registered: install a package that declares an
openmodels estimator plugin, or pass `--estimators module:attribute` (for example
`--estimators chemotools.utils.discovery:all_estimators`). In Python, pass
`serializer=SklearnSerializer(custom_estimators=...)` to `load`.

## Private stores

The simplest way is to log in with the [GitHub CLI](https://cli.github.com/) once. After that, private stores
work like public ones:

```bash
gh auth login                                        # once: GitHub.com, then follow the browser prompt
openmodels store add gh:acme/private-models
openmodels pull gh:acme/private-models/soil-oc
```

```python
import openmodels_hub

model = openmodels_hub.load("gh:acme/private-models/soil-oc@1.2.0")   # same login, nothing to pass
```

If the organization uses SAML single sign-on, authorize the GitHub CLI for it when the browser asks (or later,
under your GitHub settings, *Applications*).

The client needs a GitHub token that can read the repository. It uses, in order:

1. the `GITHUB_TOKEN` environment variable;
2. `GH_TOKEN`;
3. the token of the GitHub CLI, if you're logged in (`gh auth login`).

A token in `GITHUB_TOKEN` or `GH_TOKEN` is used instead of your `gh` login. If a private store you can open on
GitHub gives an access error, check whether one of them is set to a token for something else.

Without the GitHub CLI, for example on a server, set `GITHUB_TOKEN`. A
[fine-grained token](https://github.com/settings/personal-access-tokens) with read-only **Contents** access to
the store's repository is enough. If the organization uses SAML single sign-on, authorize the token for it.
Tokens are never accepted on the command line.

With a token, the client reads the store through the GitHub API. The token is sent only to `api.github.com`:
never to other hosts a catalog points to, and never past a redirect (release downloads redirect to a signed URL
that needs none).

In GitHub Actions, the built-in `GITHUB_TOKEN` only reads the workflow's own repository. To pull from another
private store, use a fine-grained token stored as a secret, or a GitHub App token.

## Where files are kept

| What | Where |
|---|---|
| The stores you added (`stores.json`) | the user config folder, e.g. `~/.config/openmodels-hub` |
| The key saved by `openmodels login` (`credentials.json`) | the same folder |
| Catalogs and model files | the user cache folder, e.g. `~/.cache/openmodels-hub` |

`OPENMODELS_HUB_HOME` puts both under one folder.
