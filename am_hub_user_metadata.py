"""Allowlisted, read-only account metadata for browser display/export."""

USER_METADATA_COLUMNS = ("username", "role", "name", "cliente", "activo", "idioma")


def user_metadata_view(frame):
    """Only these columns may cross the account registry's UI boundary.

    Do not use hidden column_config to redact secrets: it still sends data.
    A separate copy prevents other columns from being serialized by Streamlit.
    """
    if not frame.columns.is_unique:
        raise ValueError("La tabla de usuarios contiene columnas ambiguas.")
    return frame.loc[:, list(USER_METADATA_COLUMNS)].copy().reset_index(drop=True)
