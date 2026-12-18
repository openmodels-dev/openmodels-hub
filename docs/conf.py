# Configuration file for the Sphinx documentation builder.

import shutil
from importlib.metadata import version as _package_version
from pathlib import Path

project = "openmodels-hub"
copyright = "2026, Alejandro Gutierrez"
author = "Alejandro Gutierrez"
# The installed package's version (the docs build installs it), so it can't go stale.
release = _package_version("openmodels-hub")
version = ".".join(release.split(".")[:2])
html_title = "openmodels-hub"

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.intersphinx",
    "myst_parser",
]

source_suffix = {
    ".rst": "restructuredtext",
    ".md": "markdown",
}

# Anchors for "##" and "###" headings, so pages can link to [a section](#its-title).
myst_heading_anchors = 3

language = "en"
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store"]

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
}

html_theme = "pydata_sphinx_theme"
html_static_path = ["_static"]
html_theme_options = {
    # Light and dark versions: the logos are black, so dark mode gets a white copy.
    "logo": {
        "image_light": "_static/logoOpenmodels_hub.svg",
        "image_dark": "_static/logoOpenmodels_hub_dark.svg",
        "text": "openmodels-hub",
        "alt_text": "openmodels-hub",
    },
    "icon_links": [
        {
            "name": "GitHub",
            "url": "https://github.com/openmodels-dev/openmodels-hub",
            "icon": "fa-brands fa-github",
        },
        {
            "name": "openmodels",
            "url": "https://openmodels-dev.github.io/openmodels/",
            "icon": "fa-solid fa-book",
        },
    ],
    "navbar_align": "left",
}


# Publish the catalog JSON Schema at <docs>/schemas/, the URL its "$id" names.
_SCHEMAS = Path(__file__).resolve().parent.parent / "openmodels_hub" / "schemas"


def _copy_schemas(app, exception):
    if exception is None and app.builder.format == "html":
        target = Path(app.outdir) / "schemas"
        target.mkdir(parents=True, exist_ok=True)
        for schema in _SCHEMAS.glob("*.json"):
            shutil.copy2(schema, target / schema.name)


def setup(app):
    app.connect("build-finished", _copy_schemas)
