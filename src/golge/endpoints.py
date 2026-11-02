"""Lookup of network endpoints declared in ``configs/endpoints.toml``."""

from golge.config import load_config


def endpoint(service: str, key: str) -> str:
    """Return one URL from ``configs/endpoints.toml``.

    Parameters
    ----------
    service
        Table name, for example ``"exofop"``.
    key
        Key inside the table, for example ``"toi_csv"``.

    Returns
    -------
    str
        The URL.

    Raises
    ------
    KeyError
        If the service or key is not declared.
    """
    table = load_config("endpoints")
    try:
        value = table[service][key]
    except KeyError as exc:
        msg = f"endpoint {service}.{key} is not declared in configs/endpoints.toml"
        raise KeyError(msg) from exc
    return str(value)
