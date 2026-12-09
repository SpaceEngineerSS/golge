# GÖLGE

GÖLGE searches TESS full-frame-image light curves of stars observed only in full-frame images for long-period single transits and for duo-transits whose two events lie in sectors observed years apart. It vets the resulting candidates at the flux and pixel level, characterises their host stars with Gaia, fits the transits with a posterior over period, checks them against published catalogs, and prepares dossiers for manual submission to ExoFOP-TESS as community TOIs.

## Install

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/).

```
uv sync
uv run golge info
```

On a Linux host install the locked versions with uv's own Python (a system Python 3.12 without its headers cannot build one dependency, ultranest); `scripts/linux_install.sh` does this from an unpacked archive:

```
uv sync --frozen --python 3.12 --python-preference only-managed
```

## Author

Mehmet Gümüş, https://github.com/SpaceEngineerSS
