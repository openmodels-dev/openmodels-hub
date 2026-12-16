# Model store catalog

A **model store** is a git repository, usually on GitHub, that publishes openmodels files. Its catalog,
`openmodels-store.json` at the repository root, lists the models, their versions and where each file is. Anyone
can read a store with `openmodels-hub`; no account is needed.

This page describes version 1 of the catalog format, `openmodels-store/1`. Its JSON Schema (draft 2020-12) is
published at
[`schemas/openmodels-store-1.schema.json`](https://openmodels-dev.github.io/openmodels-hub/schemas/openmodels-store-1.schema.json)
and ships inside the package (`openmodels_hub.catalog.catalog_schema()`).

```{note}
You don't write the catalog by hand: `openmodels store index` builds it from the model files in the repository
(see [Publishing a store](publishing.md)). This page describes what it produces, for readers of catalogs.
```

## Example

```{literalinclude} ../tests/data/openmodels-store.json
:language: json
```

## The store

| Field | Required | Meaning |
|---|---|---|
| `schema` | yes | Always `"openmodels-store/1"` for this version. |
| `name` | yes | Short name of the store, used on the command line. See [Names](#names). |
| `owner` | no | `{"name": ..., "url": ..., "email": ...}`; `name` is required inside it, `url` must be `https`. |
| `description` | no | One line about the store. |
| `homepage` | no | An `https` URL. |
| `keys` | no | Public keys the store signs its files with. Empty until store signing is released. |
| `models` | yes | The models in the store; see below. Names are unique within a store. |

## A model

| Field | Required | Meaning |
|---|---|---|
| `name` | yes | The model's name, unique in the store. |
| `description` | no | What the model predicts, from what data. |
| `license` | no | An [SPDX license expression](https://spdx.org/licenses/), such as `CC-BY-4.0`. Use `LicenseRef-<name>` for your own terms. |
| `keywords` | no | Words to find the model by. |
| `tags` | no | Named pointers to versions, such as `{"latest": "1.2.0"}`. `latest` is what a pull without a version gets. |
| `versions` | yes | At least one version; see below. |

## A version

Everything in a version except `version`, `url` and `published` comes from the file itself: `store index` reads
it with openmodels, so readers can search and filter without downloading any model.

| Field | Required | Meaning |
|---|---|---|
| `version` | yes | The version's label, unique within the model, such as `1.2.0`. |
| `url` | yes | Where the file is. See [File URLs](#file-urls). |
| `format` | yes | The file's encoding: `json`, `yaml` or `msgpack`. Pickle is not allowed in a store, since loading a pickle runs code. |
| `format_version` | no | The openmodels wire format version written in the file, such as `4.2`. |
| `size` | yes | The file's size in bytes. |
| `fingerprint` | yes | `{"algorithm": "sha256", "value": "<64 hex digits>"}`: the openmodels fingerprint of the file's content (`openmodels.fingerprint()`). |
| `signature` | yes | The model's input contract; see [Signature](#signature). |
| `verification` | no | Summary of the file's self-verification rows: `rows`, `methods` and the tolerances, from `openmodels.inspect()`. |
| `packages` | no | Versions of the estimator packages the file was saved with, such as `{"sklearn": "1.9.1", "chemotools": "0.4.4"}`. |
| `runtimes` | no | Named runtimes where the file's verification passed. |
| `published` | no | Date the version was added, `YYYY-MM-DD`. |
| `attestations` | no | Cryptographic signatures over the fingerprint. Defined with store signing. |

A version is identified by its fingerprint. The version label and tags are names for it, so the same label
must never point to a different file: publish a new version instead.

### Signature

`signature` is what `openmodels.signature()` returns for the file: whether the model is fitted, what it takes
(`inputs`) and what it gives (`outputs`: the task, the classes of a classifier, its methods). It's called a
signature as in a function signature. It has nothing to do with cryptographic signatures, which go in
`attestations`.

One change from the library's output keeps catalogs small: the per-feature names (`inputs.feature_names`) are
left out. When they form an axis (all numbers, strictly increasing or decreasing, such as the wavenumbers of a
spectrum), the catalog keeps the first and last as `inputs.axis`, so
`{"n_features": 1000, "axis": {"first": 4000, "last": 1003}}` describes a 1000-point spectrum from 4000 to 1003.
Other names, such as the columns of tabular data, leave only `n_features`. The full names are still in the file,
and `openmodels inspect` shows them.

### File URLs

A version's `url` is one of:

- a **path relative to the catalog**, for a file in the repository: `models/soil-oc/1.2.0/model.json`. It must
  not start with `/`, contain a `..` segment, a backslash, a query (`?`) or a fragment (`#`);
- an **absolute `https` URL**, such as a GitHub release asset. Use one for files over a few megabytes or for
  stores that publish often, so the repository stays small.

Plain `http`, `file:` and other schemes are not allowed.

### Names

Store, model and tag names use lowercase letters, digits, `.`, `_` and `-`, start with a letter or digit, and are
at most 64 characters. Version labels may also use uppercase letters and `+`.

## Reading a catalog safely

A model file from a store is untrusted until it's checked. A reader:

1. refuses a catalog whose `schema` names a major version it doesn't know, and a catalog that fails the JSON
   Schema;
2. refuses duplicate model names, duplicate versions of a model, and tags that point to a version that isn't
   listed;
3. resolves a relative `url` against the catalog's own location, and never follows it out of the store;
4. stops a download that goes past `size`;
5. checks the downloaded file's fingerprint against the catalog, and refuses the file on a mismatch, before
   building any model from it.

Without `attestations`, a fingerprint proves the file is the one the catalog lists, not who published the
catalog. Store signing adds that.

## Extending the format

Readers ignore fields they don't know, so a catalog can carry more than this page describes. The openmodels Hub
uses this rule: the manifest it sends to devices is this format plus its own fields. Changes to version 1 only
add optional fields; anything that would make an old reader misread a catalog goes in `openmodels-store/2`.
