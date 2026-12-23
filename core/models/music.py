import uuid
from typing import Optional

from django.db import models
from django.db.models import Q

from core.music_text import normalize_text, parse_title_variants
from core.templatetags.core_extras import artist_list


def _match_candidate_by_artist(
    candidates: list["Track"], artist: Optional[str]
) -> Optional["Track"]:
    if not candidates:
        return None
    if not artist or not artist.strip():
        return candidates[0]

    artist_norm = normalize_text(artist)
    requested_parts = {
        norm for p in artist.split(",") if (norm := normalize_text(p))
    }

    for candidate in candidates:
        track_artist_norms = {
            norm
            for a in candidate.artists.all()
            if (norm := normalize_text(a.name))
        }
        if normalize_text(candidate.artist_string) == artist_norm or (
            requested_parts and track_artist_norms == requested_parts
        ):
            return candidate

    for candidate in candidates:
        track_artist_norms = {
            norm
            for a in candidate.artists.all()
            if (norm := normalize_text(a.name))
        }
        if (artist_norm and artist_norm in track_artist_norms) or bool(
            track_artist_norms & requested_parts
        ):
            return candidate

    return None


def _match_normalized_title(
    tracks: list["Track"], clean_title: str, artist: Optional[str]
) -> Optional["Track"]:
    req_raw, req_clean, req_base, req_tags = parse_title_variants(clean_title)
    if not req_clean:
        return None

    raw_matches: list[Track] = []
    clean_matches: list[Track] = []
    variant_matches: list[Track] = []

    for track in tracks:
        t_raw, t_clean, t_base, t_tags = parse_title_variants(track.title)
        if t_raw == req_raw:
            raw_matches.append(track)
        elif t_clean == req_clean and t_tags == req_tags:
            clean_matches.append(track)
        elif req_tags and t_tags == req_tags and t_base == req_base:
            variant_matches.append(track)

    for bucket in (raw_matches, clean_matches, variant_matches):
        matched = _match_candidate_by_artist(bucket, artist)
        if matched is not None:
            return matched

    return None


class Artist(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(
        max_length=255, blank=False, null=False, unique=True
    )

    # Spotify data
    spotify_uri = models.CharField(
        max_length=255, blank=True, null=True, unique=True
    )
    spotify_url = models.CharField(max_length=255, blank=True, null=True)

    # Boolean field to check if artist is from spotify
    is_non_spotify = models.BooleanField(default=False)

    def __str__(self):
        return self.name


class Track(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=255, blank=False, null=False)
    artists = models.ManyToManyField(Artist)

    # Spotify data
    spotify_uri = models.CharField(
        max_length=255, blank=True, null=True, unique=True
    )
    preview_url = models.CharField(max_length=255, blank=True, null=True)
    spotify_url = models.CharField(max_length=255, blank=True, null=True)
    image_url = models.CharField(max_length=255, blank=True, null=True)

    # Boolean field to check if track is from spotify
    is_non_spotify = models.BooleanField(default=False)

    @property
    def artist_string(self) -> str:
        return artist_list(self.artists.all().order_by("name"))

    @staticmethod
    def find_by_uri_or_title(
        spotify_uri: Optional[str],
        title: Optional[str],
        artist: Optional[str] = None,
    ) -> Optional["Track"]:
        if spotify_uri:
            track = Track.objects.filter(spotify_uri=spotify_uri).first()
            if track is not None:
                return track
        if not title or not title.strip():
            return None

        clean_title = title.strip()
        candidates = list(
            Track.objects.filter(title__iexact=clean_title).prefetch_related(
                "artists"
            )
        )
        candidates.sort(key=lambda t: t.title != clean_title)
        matched = _match_candidate_by_artist(candidates, artist)
        if matched is not None:
            return matched

        if artist and artist.strip():
            artist_parts = [p.strip() for p in artist.split(",") if p.strip()]
            artist_query = Q()
            for part in artist_parts:
                artist_query |= Q(artists__name__iexact=part)
            narrowed = list(
                Track.objects.filter(artist_query)
                .distinct()
                .prefetch_related("artists")
            )
            matched = _match_normalized_title(narrowed, clean_title, artist)
            if matched is not None:
                return matched

        all_tracks = list(Track.objects.prefetch_related("artists"))
        return _match_normalized_title(all_tracks, clean_title, artist)

    @property
    def full_track_string(self):
        return self.title + " - " + self.artist_string

    def __str__(self):
        result = self.title + " - " + self.artist_string
        if self.is_non_spotify:
            result += " (Non Spotify)"
        return result
