"""Store Gmail OAuth tokens in the operating system credential vault."""

from __future__ import annotations

import json
from pathlib import Path

_SERVICE_NAME = "business-hub.gmail.oauth"


def _account_name(token_path: str | Path) -> str:
    return str(Path(token_path).expanduser().resolve())


def load_token(token_path: str | Path) -> dict | None:
    """Load a token from the OS vault, migrating an old JSON token file once."""
    try:
        import keyring
    except ImportError as exc:
        raise RuntimeError(
            "Secure Gmail token storage requires the keyring package. "
            "Install project requirements and try again."
        ) from exc

    path = Path(token_path).expanduser()
    account = _account_name(path)
    stored = keyring.get_password(_SERVICE_NAME, account)
    if stored:
        return json.loads(stored)

    if not path.exists():
        return None

    # Migrate existing plaintext token files, then remove them only after the
    # credential vault confirms the token was saved.
    token_data = json.loads(path.read_text(encoding="utf-8"))
    keyring.set_password(_SERVICE_NAME, account, json.dumps(token_data))
    path.unlink()
    return token_data


def save_token(token_path: str | Path, token_data: dict) -> None:
    """Save token data only in the OS credential vault, never as plaintext."""
    try:
        import keyring
    except ImportError as exc:
        raise RuntimeError(
            "Secure Gmail token storage requires the keyring package. "
            "Install project requirements and try again."
        ) from exc

    path = Path(token_path).expanduser()
    keyring.set_password(
        _SERVICE_NAME,
        _account_name(path),
        json.dumps(token_data),
    )
    if path.exists():
        path.unlink()
