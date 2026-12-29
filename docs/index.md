# openmodels-hub

Share [openmodels](https://openmodels-dev.github.io/openmodels/) files, in model stores on GitHub or on the
[openmodels Hub](https://openmodelshub.com). Models are checked by fingerprint before anything is loaded.

```{note}
Alpha: expect changes before 1.0.
```

```bash
pip install openmodels-hub
openmodels pull gh:acme/spectra-models/soil-oc     # from a GitHub store
openmodels pull alice/soil-oc                      # from the Hub
```

The Hub is still under development, and new accounts are by invitation. See [Using the openmodels Hub](hub.md).

```{toctree}
:maxdepth: 2

using-stores
publishing
stores
hub
```
