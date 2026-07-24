from pydantic import BaseModel


class ReleaseOut(BaseModel):
    latest_build: str | None
    download_url: str | None
    # Short points about what's in latest_build, in order; empty if none were recorded.
    update_notes: list[str] = []
