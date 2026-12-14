"""The user's settings, from ~/.config/apple-mail-tools/config.toml.

There is deliberately no command-line option or environment variable to
override a setting here: hiding a message should take an edit to this
file, not a flag any caller can pass.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from .store import MailError


@dataclass(frozen=True)
class Config:
    # Case-insensitive substrings; a message whose subject contains one is
    # hidden from every tool, as if it did not exist.
    hide_subjects: tuple[str, ...] = ()


def load_config(path: Path | None = None) -> Config:
    """Read the config file; a missing file means the defaults.

    A file that is present but cannot be used is an error, never "hide
    nothing", and so is an unknown key, which is most likely a typo.
    """
    path = path or default_path()
    try:
        with path.open("rb") as file:
            data = tomllib.load(file)
    except FileNotFoundError:
        return Config()
    # ValueError covers TOMLDecodeError and UnicodeDecodeError (bad UTF-8).
    except (OSError, ValueError) as error:
        raise MailError(f"Cannot read {path}: {error}") from error
    unknown = sorted(set(data) - {"hide_subjects"})
    if unknown:
        raise MailError(f"{path}: unknown setting {', '.join(unknown)}")
    patterns = data.get("hide_subjects", [])
    # A pattern padded with spaces would silently match less than meant.
    if not isinstance(patterns, list) or not all(
        isinstance(p, str) and p and p == p.strip() for p in patterns
    ):
        raise MailError(
            f"{path}: hide_subjects must be a list of non-empty strings"
            " without leading or trailing spaces"
        )
    return Config(hide_subjects=tuple(patterns))


def default_path() -> Path:
    return Path.home() / ".config" / "apple-mail-tools" / "config.toml"
