# <img src="https://raw.githubusercontent.com/openmodels-dev/openmodels-hub/main/docs/_static/logoOpenmodels_hub.svg" alt="" width="96" align="top" />&nbsp;&nbsp;&nbsp;openmodels-hub

Share [openmodels](https://github.com/openmodels-dev/openmodels) files. `openmodels-hub` adds commands to the
`openmodels` command line to pull models from **model stores**: GitHub repositories with a catalog of openmodels
files. It also pushes and pulls models on the [openmodels Hub](https://openmodelshub.com), which is still under
development. Models are checked by fingerprint before anything is loaded.

> **Status: alpha.** Expect changes before 1.0.

The core `openmodels` library stays network-free: everything that uses the network lives in this package and
plugs into the `openmodels` command through the `openmodels.cli` entry-point group.

## Install

```bash
pip install openmodels-hub
```

## Use a GitHub store

```bash
openmodels pull gh:acme/spectra-models/soil-oc@1.2.0     # no account needed
openmodels store add gh:acme/spectra-models --name acme
openmodels search soil
```

```python
import openmodels_hub

model = openmodels_hub.load("gh:acme/spectra-models/soil-oc:latest")
```

Private stores use your GitHub token (`GITHUB_TOKEN` or `gh auth login`).

## Use the Hub

> **The Hub is still under development.** New accounts are by invitation: the
> [sign-in page](https://openmodelshub.com/sign-in) says how to ask for one.

```bash
openmodels login                                         # paste a key from openmodelshub.com/keys
openmodels push soil.json alice/soil-oc                  # private, unless you add --public --license MIT
openmodels pull alice/soil-oc@1
```

```python
import openmodels_hub

model = openmodels_hub.load("alice/soil-oc")
```

Public models need no account to pull.

## Checks

Every file, from a store or the Hub, is checked before anything is built from it: its size and fingerprint against
what the store's catalog or the Hub lists, then `openmodels inspect`.

## Development

```bash
git clone https://github.com/openmodels-dev/openmodels-hub.git
cd openmodels-hub
poetry install
poetry run pytest
poetry run openmodels --help   # lists login, push, pull, store and search
```

## Documentation

[openmodels-dev.github.io/openmodels-hub](https://openmodels-dev.github.io/openmodels-hub/)

## License

MIT. See [LICENSE](LICENSE).
