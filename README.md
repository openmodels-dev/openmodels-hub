# openmodels-hub

Share [openmodels](https://github.com/openmodels-dev/openmodels) files. `openmodels-hub` adds commands to the
`openmodels` command line to pull models from **model stores**: GitHub repositories with a catalog of
openmodels files, checked by fingerprint before anything is loaded. Later it will also talk to the openmodels
Hub (`login`, `push`, `deploy`).

> **Status: in development.** Nothing is released yet; the first release (0.1.0) brings `openmodels store`
> and `openmodels pull`.

The core `openmodels` library stays network-free: everything that uses the network lives in this package and
plugs into the `openmodels` command through the `openmodels.cli` entry-point group.

## Install

Once released:

```bash
pip install openmodels-hub
```

## Development

```bash
git clone https://github.com/openmodels-dev/openmodels-hub.git
cd openmodels-hub
poetry install
poetry run pytest
poetry run openmodels --help   # lists the `store` command
```

## Documentation

[openmodels-dev.github.io/openmodels-hub](https://openmodels-dev.github.io/openmodels-hub/)

## License

MIT. See [LICENSE](LICENSE).
