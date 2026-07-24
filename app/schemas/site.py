from pydantic import BaseModel


class SiteOut(BaseModel):
    # All null when no site is configured (`custom-tile.json`).
    url: str | None = None
    # Null leaves the app to use its own generic label.
    name: str | None = None
    # Sent back as `GET /site/icon?v=...`, purely so a changed icon gets a new URL.
    icon_version: str | None = None
