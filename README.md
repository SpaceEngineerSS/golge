# GÖLGE

GÖLGE searches TESS full-frame-image light curves of stars observed only in full-frame images for long-period single transits and for duo-transits whose two events lie in sectors observed years apart. It vets the resulting candidates at the flux and pixel level, characterises their host stars with Gaia, fits the transits with a posterior over period, checks them against published catalogs, and prepares dossiers for manual submission to ExoFOP-TESS as community TOIs.

## Install

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/).

```
uv sync
uv run golge info
```

## Author

Mehmet Gümüş, https://github.com/SpaceEngineerSS
