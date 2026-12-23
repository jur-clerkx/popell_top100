import re
import unicodedata
from dataclasses import dataclass
from typing import Optional
from django.db import models, transaction
from django.db.models import Count, Q

from rapidfuzz import fuzz, process

from core.models.music import Artist, Track
from core.models.voting import HitList, Vote
from core.spotify import spotify

_TRAILING_SUFFIX_RE = re.compile(
    r"(?:\s*\(([^()]*)\)|\s*\[([^\[\]]*)\]|\s+[-–—]\s+([^-–—]+))\s*$"
)

_EDITION_KEYWORDS_RE = re.compile(
    r"\b(?:"
    r"remaster(?:ed)?|deluxe|edition|version|single|album|"
    r"radio\s+edit|edit|mono|stereo|anniversary|bonus|"
    r"explicit|clean|original(?:\s+mix)?|extended|"
    r"re-?recorded|reissue|digital|featuring|"
    r"(?:19|20)\d{2}"
    r")\b|\b(?:feat|ft)(?:\.|\b)",
    re.IGNORECASE,
)

_VARIANT_KEYWORDS_RE = re.compile(
    r"\b(?:"
    r"live|acoustic|remix|unplugged|cover|karaoke|"
    r"instrumental|demo|medley|mashup|uptempo|dub|"
    r"club\s+mix|vip"
    r")\b",
    re.IGNORECASE,
)


def _normalize_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_folded = "".join(
        ch for ch in decomposed if not unicodedata.combining(ch)
    )
    lowered = ascii_folded.lower()
    lowered = lowered.replace("\u2018", "'").replace("\u2019", "'")
    lowered = lowered.replace("`", "'")
    lowered = lowered.replace("\u2013", "-").replace("\u2014", "-")
    lowered = lowered.replace("'", "").replace("/", "")
    lowered = lowered.replace("&", " and ")
    lowered = re.sub(r"[^a-z0-9\s]", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def _parse_title_variants(
    title: str,
) -> tuple[str, str, str, frozenset[str]]:
    raw_title = _normalize_text(title)
    remaining = title.strip()
    kept_variant_segments: list[str] = []
    variant_tags: set[str] = set()

    while True:
        match = _TRAILING_SUFFIX_RE.search(remaining)
        if not match:
            break
        segment = (
            match.group(1) or match.group(2) or match.group(3) or ""
        ).strip()
        prefix = remaining[: match.start()].strip()
        if not _normalize_text(prefix):
            break

        found_variants = [
            re.sub(r"\s+", " ", tag.lower()).strip()
            for tag in _VARIANT_KEYWORDS_RE.findall(segment)
        ]
        if found_variants:
            variant_tags.update(found_variants)
            kept_variant_segments.append(segment)
            remaining = prefix
            continue

        if _EDITION_KEYWORDS_RE.search(segment):
            remaining = prefix
            continue

        break

    base_title = _normalize_text(remaining)
    if kept_variant_segments:
        kept_variant_segments.reverse()
        clean_title = _normalize_text(
            remaining + " " + " ".join(kept_variant_segments)
        )
    else:
        clean_title = base_title

    return raw_title, clean_title, base_title, frozenset(variant_tags)


def _choose_recommended_keep(
    track_a: Track, votes_a: int, track_b: Track, votes_b: int
) -> tuple[Track, int, Track, int]:
    key_a = (
        not track_a.is_non_spotify,
        votes_a,
        bool(track_a.spotify_url),
        bool(track_a.image_url),
        -len(track_a.title),
        str(track_a.id),
    )
    key_b = (
        not track_b.is_non_spotify,
        votes_b,
        bool(track_b.spotify_url),
        bool(track_b.image_url),
        -len(track_b.title),
        str(track_b.id),
    )
    if key_a >= key_b:
        return track_a, votes_a, track_b, votes_b
    return track_b, votes_b, track_a, votes_a


@dataclass(frozen=True)
class SimilarTrackMatch:
    track_a: Track
    track_b: Track
    score: int
    title_score: int
    artist_score: int
    reason: str
    recommended_keep: Track
    recommended_remove: Track
    keep_votes: int
    remove_votes: int


@dataclass(frozen=True)
class _TrackFingerprint:
    track: Track
    votes: int
    raw_title: str
    clean_title: str
    base_title: str
    variant_tags: frozenset[str]
    artist_names: frozenset[str]
    artist_joined: str


class ArtistService:
    @staticmethod
    def get_or_create_artist_by_uri(artist_uri):
        try:
            return Artist.objects.get(spotify_uri=artist_uri)
        except models.ObjectDoesNotExist:  # Create artist in the database
            # Check for similar name
            artist_json = spotify.get_artist_by_uri(artist_uri)
            same_artist = Artist.objects.filter(name=artist_json.name).first()
            if same_artist:
                return same_artist
            artist = Artist(
                name=artist_json.name,
                spotify_uri=artist_json.id,
                spotify_url=artist_json.spotify_url,
                is_non_spotify=False,
            )
            artist.save()
            return artist

    @staticmethod
    def create_custom_artist(name):
        existing = Artist.objects.filter(name=name).first()
        if existing:
            return existing
        artist = Artist(name=name, is_non_spotify=True)
        artist.save()
        return artist


class TrackService:
    @staticmethod
    def get_or_create_song_by_uri(song_uri):
        if song_uri.startswith("spotify:track:"):
            return TrackService.get_or_create_song_by_spotify_uri(song_uri)
        else:
            return Track.objects.get(id=song_uri)

    @staticmethod
    def get_or_create_song_by_spotify_uri(song_uri):
        try:
            return Track.objects.get(spotify_uri=song_uri)
        except models.ObjectDoesNotExist:  # Create track in the database
            track_json = spotify.get_track_by_uri(song_uri)
            artists = []
            for artist_json in track_json.track_artists:
                artists.append(
                    ArtistService.get_or_create_artist_by_uri(artist_json.id)
                )
            if existing_track := TrackService.find_track_by_title_and_artists(
                title=track_json.track_name, artists=artists
            ):
                return existing_track
            track = Track(
                title=track_json.track_name,
                spotify_uri=track_json.id,
                spotify_url=track_json.spotify_url,
                preview_url=track_json.preview_url,
                image_url=track_json.image,
                is_non_spotify=False,
            )
            track.save()
            for artist in artists:
                track.artists.add(artist)
            return track

    @staticmethod
    @transaction.atomic
    def find_track_by_title_and_artists(
        title: str, artists: list[Artist]
    ) -> Optional[Track]:
        tracks = Track.objects.filter(title=title)
        for track in tracks:
            track_artists = list(track.artists.all())
            if len(track_artists) != len(artists):
                continue
            artist_names_in_track = sorted(
                [artist.name for artist in track_artists]
            )
            artist_names_to_check = sorted([artist.name for artist in artists])
            if artist_names_in_track == artist_names_to_check:
                return track
        return None

    @staticmethod
    @transaction.atomic
    def create_custom_track(track_title, track_artist):
        artist = ArtistService.create_custom_artist(track_artist)
        track = Track(title=track_title, is_non_spotify=True)
        track.save()
        track.artists.add(artist)
        return track

    @staticmethod
    @transaction.atomic
    def merge_tracks(from_id, to_id) -> int:
        """Merge votes from from_track into to_track and delete from_track."""
        if str(from_id) == str(to_id):
            raise ValueError("Cannot merge a track into itself.")
        from_track = Track.objects.get(id=from_id)
        to_track = Track.objects.get(id=to_id)
        moved_votes = Vote.objects.filter(track=from_track).update(
            track=to_track
        )
        from_track.delete()
        return moved_votes


class SimilarTrackService:
    @staticmethod
    def get_similar_tracks(
        threshold: int = 75,
        scope: str = "all",
        hitlist: Optional[HitList] = None,
    ) -> list[SimilarTrackMatch]:
        qs = Track.objects.prefetch_related("artists")
        if scope == "current" and hitlist is not None:
            qs = qs.filter(vote__submission__hit_list=hitlist).annotate(
                vote_count=Count(
                    "vote",
                    filter=Q(vote__submission__hit_list=hitlist),
                    distinct=True,
                )
            )
        else:
            qs = qs.annotate(vote_count=Count("vote", distinct=True))
            if scope == "voted":
                qs = qs.filter(vote_count__gt=0)

        tracks = list(qs)
        if len(tracks) < 2:
            return []

        fingerprints: list[_TrackFingerprint] = []
        for track in tracks:
            raw_title, clean_title, base_title, variant_tags = (
                _parse_title_variants(track.title)
            )
            artist_names = frozenset(
                normalized
                for artist in track.artists.all()
                if (normalized := _normalize_text(artist.name))
            )
            fingerprints.append(
                _TrackFingerprint(
                    track=track,
                    votes=int(getattr(track, "vote_count", 0)),
                    raw_title=raw_title,
                    clean_title=clean_title,
                    base_title=base_title,
                    variant_tags=variant_tags,
                    artist_names=artist_names,
                    artist_joined=" ".join(sorted(artist_names)),
                )
            )

        base_titles = [fp.base_title for fp in fingerprints]
        results: list[SimilarTrackMatch] = []

        for i in range(len(fingerprints) - 1):
            fp_a = fingerprints[i]
            for _, base_t_score, offset in process.extract_iter(
                fp_a.base_title,
                base_titles[i + 1 :],
                scorer=fuzz.ratio,
                score_cutoff=65,
            ):
                j = i + 1 + offset
                fp_b = fingerprints[j]

                if (
                    fp_a.artist_names
                    and fp_a.artist_names == fp_b.artist_names
                ):
                    artist_score = 100.0
                elif fp_a.artist_names & fp_b.artist_names:
                    artist_score = max(
                        90.0,
                        fuzz.token_sort_ratio(
                            fp_a.artist_joined, fp_b.artist_joined
                        ),
                    )
                else:
                    artist_score = fuzz.token_sort_ratio(
                        fp_a.artist_joined, fp_b.artist_joined
                    )

                if artist_score < 60:
                    continue

                raw_t_score = fuzz.ratio(fp_a.raw_title, fp_b.raw_title)
                clean_t_score = fuzz.ratio(fp_a.clean_title, fp_b.clean_title)
                variant_mismatch = fp_a.variant_tags != fp_b.variant_tags

                if fp_a.raw_title == fp_b.raw_title and artist_score == 100.0:
                    effective_title_score = 100
                    score = 100
                    reason = "Exacte titel & artiest"
                elif (
                    not variant_mismatch
                    and fp_a.clean_title == fp_b.clean_title
                    and artist_score >= 90.0
                ):
                    effective_title_score = 100
                    score = 98 if artist_score == 100.0 else 95
                    reason = "Remaster / editie"
                elif variant_mismatch:
                    effective_title_score = int(round(base_t_score))
                    score = max(
                        0,
                        int(round(0.65 * base_t_score + 0.35 * artist_score))
                        - 10,
                    )
                    reason = "Andere versie (live / remix)"
                else:
                    best_title = max(raw_t_score, clean_t_score)
                    effective_title_score = int(round(best_title))
                    if effective_title_score < 65:
                        continue
                    score = int(
                        round(
                            0.65 * effective_title_score + 0.35 * artist_score
                        )
                    )
                    reason = (
                        "Remaster / editie"
                        if clean_t_score > raw_t_score + 5
                        else "Hoge overeenkomst"
                    )

                if score < threshold:
                    continue

                keep, keep_votes, remove, remove_votes = (
                    _choose_recommended_keep(
                        fp_a.track, fp_a.votes, fp_b.track, fp_b.votes
                    )
                )
                results.append(
                    SimilarTrackMatch(
                        track_a=fp_a.track,
                        track_b=fp_b.track,
                        score=score,
                        title_score=effective_title_score,
                        artist_score=int(round(artist_score)),
                        reason=reason,
                        recommended_keep=keep,
                        recommended_remove=remove,
                        keep_votes=keep_votes,
                        remove_votes=remove_votes,
                    )
                )

        results.sort(
            key=lambda m: (m.score, m.keep_votes + m.remove_votes),
            reverse=True,
        )
        return results
