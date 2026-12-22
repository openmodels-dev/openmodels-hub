# <img src="https://raw.githubusercontent.com/openmodels-dev/openmodels-hub/main/docs/_static/logoOpenmodels_hub.svg" alt="" width="96" align="top" />&nbsp;&nbsp;&nbsp;openmodels-hub

Share [openmodels](https://github.com/openmodels-dev/openmodels) files. `openmodels-hub` adds commands to the
`openmodels` command line to pull models from **model stores**: GitHub repositories with a catalog of
openmodels files, checked by fingerprint before anything is loaded.

> **Status: alpha.** Expect changes before 1.0.

The core `openmodels` library stays network-free: everything that uses the network lives in this package and
plugs into the `openmodels` command through the `openmodels.cli` entry-point group.

## Install

```bash
pip install openmodels-hub
```

## Use

```bash
openmodels pull gh:acme/spectra-models/soil-oc@1.2.0     # no account needed
openmodels store add gh:acme/spectra-models --name acme
openmodels search soil
```

```python
import openmodels_hub

model = openmodels_hub.load("gh:acme/spectra-models/soil-oc:latest")
```

Every file is checked before anything is built from it: its size and fingerprint against the store's catalog,
then `openmodels inspect`. Private stores use your GitHub token (`GITHUB_TOKEN` or `gh auth login`).

## Development

```bash
git clone https://github.com/openmodels-dev/openmodels-hub.git
cd openmodels-hub
poetry install
poetry run pytest
poetry run openmodels --help   # lists the store, search and pull commands
```

## Documentation

[openmodels-dev.github.io/openmodels-hub](https://openmodels-dev.github.io/openmodels-hub/)

## License

MIT. See [LICENSE](LICENSE).
