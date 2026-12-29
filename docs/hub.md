# Using the openmodels Hub

The [openmodels Hub](https://openmodelshub.com) stores your models and those of your organizations. Models are
private unless you make them public, and each push is a new version.

```{note}
The Hub is still under development. Anyone can pull a public model, but new accounts are by invitation: the
[sign-in page](https://openmodelshub.com/sign-in) says how to ask for one.
```

## Sign in

You need a key to push models and to pull private ones. Sign in on the website, create a key at
[openmodelshub.com/keys](https://openmodelshub.com/keys), then run:

```bash
openmodels login       # paste the key when it asks; it isn't shown
openmodels logout      # delete the key from this computer
```

A key can see, push, edit and delete models as you, in your organizations too, so treat it as a password. `logout`
doesn't stop it working elsewhere: to do that, revoke it on the website.

## Push a model

Save the model with openmodels as JSON, then give its owner and name:

```bash
openmodels push soil.json alice/soil-oc
```

The owner is your username or an organization you belong to. The first push creates the model as version 1, and
the next ones are versions 2, 3 and so on. Pushing the same file again changes nothing.

A new model is private. To let anyone see and download it, publish it with a license, which is an
[SPDX identifier](https://spdx.org/licenses/) such as `MIT`, or `proprietary`:

```bash
openmodels push soil.json alice/soil-oc --public --license MIT
```

`--public` and `--license` are for the first push. Later, change them on the model's page. In an organization, only
owners and admins can make a model public.

The Hub reads each file without loading the model. It accepts scikit-learn and chemotools models, and refuses files
that were edited or that use unsafe functions. A file can be up to 10 MB.

### Data stored in the file

A model saved with `verify=` holds a few rows of data, used to check its predictions wherever it's loaded. In a
public model, anyone can download those rows. `push` stops before sending them to a public model, and `--yes`
confirms that you want to publish them.

## Pull a model

```bash
openmodels pull alice/soil-oc              # the latest version
openmodels pull alice/soil-oc@3            # version 3
openmodels pull alice/soil-oc@3 -o soil.json
```

Or in Python:

```python
import openmodels_hub

model = openmodels_hub.load("alice/soil-oc@3")
model.predict(X)
```

Public models need no account. For private ones, `load` uses the key saved by `openmodels login`.

| Reference | Meaning |
|---|---|
| `alice/soil-oc` | The latest version. `alice/soil-oc:latest` is the same. |
| `alice/soil-oc@3` | Version 3. |
| `alice/soil-oc@sha256:88db…` | The version with this fingerprint: always exactly the same file. |

`latest` is the only tag on the Hub. A reference that starts with `gh:` or `github.com/` is a model in a
[GitHub store](using-stores.md) instead.

Files from the Hub go through the [same checks](using-stores.md#what-pull-checks) as files from a store, with the
size and fingerprint that the Hub gives. Models with third-party estimators need their classes registered in the
same way.

Pulling asks the Hub which file a reference means, so it needs the network. The exception is a
`@sha256:` reference to a file that's already in the cache.

## In CI

Create a key for it, store it as a secret, and pass it in `OPENMODELS_HUB_TOKEN`. There's no need for `login`. In
GitHub Actions:

```yaml
- run: openmodels push model.json acme/soil-oc
  env:
    OPENMODELS_HUB_TOKEN: ${{ secrets.OPENMODELS_HUB_TOKEN }}
```

This variable is used instead of the key saved by `login`. Keys are never accepted on the command line.

## Settings

| Variable | What it does |
|---|---|
| `OPENMODELS_HUB_TOKEN` | The key to use. |
| `OPENMODELS_HUB_URL` | The address of another Hub. The default is `https://openmodelshub.com`. |

`login` saves the key in `credentials.json`, in the user config folder
([where files are kept](using-stores.md#where-files-are-kept)). On Linux and macOS, only you can read that file. The
key is sent only to the Hub it was saved for, and never past a redirect.

The Hub sleeps when nobody uses it, so the first command can take several seconds.
