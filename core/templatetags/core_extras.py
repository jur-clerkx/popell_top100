from typing import Optional
from django import template

register = template.Library()


@register.filter
def artist_list(value):
    return ", ".join([artist.name for artist in value])


@register.filter
def spotify_track_id(value: Optional[str]) -> str:
    if not value:
        return ""
    prefix = "spotify:track:"
    if value.startswith(prefix):
        return value[len(prefix) :]
    return value
