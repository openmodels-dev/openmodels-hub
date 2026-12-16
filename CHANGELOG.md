# Changelog

All notable changes to openmodels-hub are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Package skeleton: the `openmodels_hub` package registers a `store` command with the `openmodels` command
  line through the `openmodels.cli` entry-point group.
- Store catalog format `openmodels-store/1` (`openmodels-store.json`): JSON Schema shipped in the package
  (`openmodels_hub.catalog.catalog_schema()`) and published with the docs, and the "Model store catalog" docs
  page.
