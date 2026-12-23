import csv
import datetime
import io
from dataclasses import dataclass
from typing import Optional

import django_excel  # type: ignore
from django.db import transaction
from django.db.models import Count, Min, Sum
from django.http import HttpResponse
from django.utils.text import slugify

from core.exceptions import NoOpenHitListException
from core.models.music import Track
from core.models.voting import HitList, Vote, VoteSubmission
from core.services.music import TrackService
from core.spotify import spotify


@dataclass(frozen=True)
class TrackEditionStats:
    hitlist: HitList
    position: Optional[int]
    total_tracks: int
    points: int
    vote_count: int
    position_change: Optional[int]


class HitListService:
    @staticmethod
    def get_by_year(year: int) -> HitList:
        hitlist = HitList.objects.filter(vote_start_date__year=year).first()
        if hitlist is None:
            raise NoOpenHitListException(f"No hitlist found for year {year}")
        return hitlist

    @staticmethod
    def create_spotify_list(hitlist: HitList, access_token: str):
        spotify.create_playlist(hitlist.name, hitlist.get_list(), access_token)

    @staticmethod
    def get_current_hitlist():
        return (
            HitList.objects.filter(
                vote_start_date__lte=datetime.datetime.now(),
                vote_end_date__gte=datetime.datetime.now(),
            )
            .prefetch_related("votesubmission_set__vote_set__track__artists")
            .first()
        )

    @staticmethod
    def export_to_excel(hitlist: HitList):
        return django_excel.make_response_from_query_sets(
            hitlist.get_list(),
            ["title", "artist_string", "score", "votes"],
            "xlsx",
            file_name=hitlist.name + ".xlsx",
        )

    @staticmethod
    def export_voters_to_csv(hitlist: HitList) -> HttpResponse:
        voters = (
            VoteSubmission.objects.filter(
                hit_list=hitlist, is_invalidated=False
            )
            .order_by("timestamp")
            .values_list("submitter_name", flat=True)
        )
        output = io.StringIO()
        output.write("\ufeff")
        writer = csv.writer(output)
        writer.writerow(["Naam"])
        for name in voters:
            writer.writerow([name])

        slug = slugify(hitlist.name) or str(hitlist.id)
        response = HttpResponse(
            output.getvalue(), content_type="text/csv; charset=utf-8"
        )
        response["Content-Disposition"] = (
            f'attachment; filename="stemmers-{slug}.csv"'
        )
        return response

    @staticmethod
    def get_track_edition_history(track: Track) -> list[TrackEditionStats]:
        hitlists = list(
            HitList.objects.all().order_by("vote_start_date", "name")
        )
        history: list[TrackEditionStats] = []
        previous_position: Optional[int] = None

        for hitlist in hitlists:
            ranked = list(
                Track.objects.filter(
                    vote__submission__hit_list=hitlist,
                    vote__submission__is_invalidated=False,
                )
                .annotate(
                    votes=Count("vote__points"),
                    score=Sum("vote__points"),
                    first_vote=Min("vote__submission__timestamp"),
                )
                .order_by("-score", "-votes", "first_vote")
                .values_list("id", "score", "votes")
            )

            position: Optional[int] = None
            points = 0
            vote_count = 0
            for idx, (track_id, score, votes) in enumerate(ranked, start=1):
                if track_id == track.id:
                    position = idx
                    points = int(score or 0)
                    vote_count = int(votes or 0)
                    break

            if position is not None and previous_position is not None:
                position_change: Optional[int] = previous_position - position
            else:
                position_change = None

            history.append(
                TrackEditionStats(
                    hitlist=hitlist,
                    position=position,
                    total_tracks=len(ranked),
                    points=points,
                    vote_count=vote_count,
                    position_change=position_change,
                )
            )
            previous_position = position

        history.reverse()
        return history


class VoteSubmissionService:
    @staticmethod
    @transaction.atomic
    def create_vote_submission(
        name, song_1_uri, song_2_uri, song_3_uri, song_4_uri, song_5_uri
    ):
        hitlist = HitListService.get_current_hitlist()
        if not hitlist:
            raise NoOpenHitListException(
                "Er is geen open hitlijst op dit moment!"
            )
        submission = VoteSubmission(submitter_name=name, hit_list=hitlist)
        submission.save()
        Vote.objects.create(
            track=TrackService.get_or_create_song_by_uri(song_1_uri),
            submission=submission,
            points=5,
        )
        Vote.objects.create(
            track=TrackService.get_or_create_song_by_uri(song_2_uri),
            submission=submission,
            points=4,
        )
        Vote.objects.create(
            track=TrackService.get_or_create_song_by_uri(song_3_uri),
            submission=submission,
            points=3,
        )
        Vote.objects.create(
            track=TrackService.get_or_create_song_by_uri(song_4_uri),
            submission=submission,
            points=2,
        )
        Vote.objects.create(
            track=TrackService.get_or_create_song_by_uri(song_5_uri),
            submission=submission,
            points=1,
        )
        return submission
