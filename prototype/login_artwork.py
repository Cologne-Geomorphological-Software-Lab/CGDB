"""The login illustration of each major version (#453).

Each major version is named after a landform and shows it on the login page.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LoginArtwork:
    """What the login page shows for one major version.

    Attributes:
        day_image: Static path of the illustration for the light theme.
        night_image: Static path of the illustration for the dark theme.
    """

    codename: str
    landform: str
    coordinates: str
    day_image: str
    night_image: str


def _version() -> str:
    pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
    with pyproject.open("rb") as file:
        version: str = tomllib.load(file)["project"]["version"]
    return version


# The full version is for superusers only (#480); public pages name the
# major version.
VERSION = _version()
MAJOR_VERSION = VERSION.split(".", maxsplit=1)[0]

LOGIN_ARTWORK: dict[str, LoginArtwork] = {
    "2": LoginArtwork(
        codename="Arica",
        landform="Morro de Arica · coastal headland",
        coordinates="18°29′ S  70°19′ W",
        day_image="assets/login/arica-day.svg",
        night_image="assets/login/arica-night.svg",
    ),
}


def current_artwork() -> LoginArtwork:
    """Return the artwork of the installed major version.

    Raises:
        KeyError: The major version has no entry in LOGIN_ARTWORK.
    """
    return LOGIN_ARTWORK[MAJOR_VERSION]
