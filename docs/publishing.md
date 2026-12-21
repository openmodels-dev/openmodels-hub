# Publishing a store

A store is a git repository with your model files, a short settings file, and the catalog that
`openmodels store index` builds from them:

```text
my-store/
├── store.toml                       # you write this
├── openmodels-store.json            # store index writes this
└── models/
    └── soil-oc/                     # the model's name
        ├── 1.1.0/model.json         # one file per version
        └── 1.2.0/model.json
```

## Save the models

Save each version with openmodels 0.4 or later, so the file carries its fingerprint and, if you want, rows that
check it on load:

```python
from openmodels import SerializationManager, SklearnSerializer

SerializationManager(SklearnSerializer()).save(
    model,
    "models/soil-oc/1.2.0/model.json",
    canonical=True,             # the same model always gives the same file: readable git diffs
    feature_names=wavenumbers,  # optional: the names of the input columns
    verify=X_check[:5],         # rows stored in the file and rerun on load
)
```

`feature_names` records what each input column is, and predictions are checked against it. A model fitted on
a pandas DataFrame records its column names by itself. In the catalog:

- names that are all numbers running in one direction (a spectral axis: wavenumbers, wavelengths) are summarised
  as their first and last value, e.g. `"axis": {"first": 4000, "last": 1000}`;
- other names (`pH`, `moisture`, `clay`) aren't copied: the catalog keeps the number of features, and the names
  stay in the file, where `openmodels inspect` shows them.

Verification rows are stored in the file: anyone who can read the store can read them. Use rows you may
publish, or leave them out. `store index` reminds you for each file that has them.

Use JSON, YAML or msgpack. Pickle files are refused.

## Write `store.toml`

```toml
name = "acme-spectra"                        # the store's short name
description = "NIR calibrations for soil"
homepage = "https://acme.example/models"     # optional

[owner]
name = "ACME Labs"
url = "https://github.com/acme"

[models.soil-oc]
description = "Soil organic carbon from NIR, 4000-1000 cm-1"
license = "CC-BY-4.0"                        # an SPDX license expression
keywords = ["nir", "soil"]
tags = { latest = "1.2.0", stable = "1.1.0" } # optional; default: latest = the highest version

[[models.soil-oc.assets]]                    # a version published as a release asset
version = "2.0.0"
url = "https://github.com/acme/spectra-models/releases/download/soil-oc-2.0.0/model.json"
```

Unknown keys are errors, so a typo (`licence`) is caught rather than ignored. Write version labels as strings;
`store index` sorts them by value, so `1.10.0` comes after `1.9.0`.

Large files (over a few megabytes) are better as release assets, so the repository stays small: upload the file
to a GitHub release and list it under `assets`. `store index` downloads it once to read it; later runs reuse its
entry while the URL is unchanged (`--refresh-assets` downloads it again).

## Build the catalog

```bash
openmodels store index            # in the store's folder; or: openmodels store index path/to/store
git add openmodels-store.json && git commit
```

For each file, `store index` reads what the catalog needs with openmodels, without loading the model: its
fingerprint, size, signature, verification summary and package versions. It refuses files that `openmodels
inspect` reports problems for (unknown classes, refused functions), and writes nothing while any problem is
left. Running it again without changes gives the same file byte for byte; a version keeps the `published` date
it was first indexed with.

| Option | What it does |
|---|---|
| `--check` | Write nothing; fail if the catalog is out of date or a file has problems. For CI. |
| `--verify` | Also load each model and rerun its verification rows. |
| `--estimators MODULE:ATTR` | Register third-party estimator classes, e.g. `chemotools.utils.discovery:all_estimators`. |
| `--refresh-assets` | Download release assets again. |

## Check it in CI

Run the check on every pull request with the
[validate-store](https://github.com/openmodels-dev/validate-store) action, so the catalog can't drift from the
files and every model is loaded and verified:

```yaml
- uses: actions/checkout@v6
- uses: openmodels-dev/validate-store@v1
```

The [store template](https://github.com/openmodels-dev/openmodels-store-template) already has this workflow.
The action installs only `openmodels-hub`, with scikit-learn. If your models use another package, such as
chemotools, see
[Models that need other packages](https://github.com/openmodels-dev/validate-store#models-that-need-other-packages).

Once the store is on GitHub, anyone can pull from it: `openmodels pull gh:<owner>/<repo>/<model>`. For a
private repository, only people whose GitHub token can read it.
