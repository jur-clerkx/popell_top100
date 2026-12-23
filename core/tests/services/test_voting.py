import csv
import datetime
import io
from unittest.mock import patch

from django.test import TestCase

from core.exceptions import NoOpenHitListException
from core.models.music import Artist, Track
from core.models.voting import HitList, Vote, VoteSubmission
from core.services.voting import HitListService


class HitListServiceTests(TestCase):
    def test_get_by_year_returns_hitlist(self):
        year = datetime.datetime.now().year
        hitlist = HitList.objects.create(
            name="TestListByYear",
            vote_start_date=datetime.datetime(year, 1, 1, 0, 0, 0),
            vote_end_date=datetime.datetime(year, 12, 31, 23, 59, 59),
            description="desc",
        )
        found = HitListService.get_by_year(year)
        self.assertIsNotNone(found)
        self.assertEqual(found.id, hitlist.id)

    def test_get_by_year_raises_when_not_found(self):
        year = 3000  # future year unlikely to have data
        with self.assertRaises(NoOpenHitListException):
            HitListService.get_by_year(year)

    def test_get_current_hitlist_returns_when_open(self):
        now = datetime.datetime.now()
        hitlist = HitList.objects.create(
            name="CurrentList",
            vote_start_date=now - datetime.timedelta(days=1),
            vote_end_date=now + datetime.timedelta(days=1),
            description="desc",
        )
        current = HitListService.get_current_hitlist()
        self.assertIsNotNone(current)
        self.assertEqual(current.id, hitlist.id)

    def test_get_current_hitlist_returns_none_when_closed(self):
        # Create a hitlist entirely in the past
        now = datetime.datetime.now()
        HitList.objects.create(
            name="PastList",
            vote_start_date=now - datetime.timedelta(days=10),
            vote_end_date=now - datetime.timedelta(days=5),
            description="desc",
        )
        current = HitListService.get_current_hitlist()
        self.assertIsNone(current)

    def test_create_spotify_list_calls_spotify_create_playlist(self):
        # Create a hitlist instance
        hitlist = HitList.objects.create(
            name="SpotifyExportList",
            vote_start_date=datetime.datetime.now()
            - datetime.timedelta(days=1),
            vote_end_date=datetime.datetime.now() + datetime.timedelta(days=1),
            description="desc",
        )
        sentinel_list = ["track_a", "track_b"]
        access_token = "token123"

        # Patch HitList.get_list to return our sentinel list and patch the spotify module imported in the service
        with patch.object(HitList, "get_list", return_value=sentinel_list):
            with patch("core.services.voting.spotify") as mock_spotify:
                HitListService.create_spotify_list(hitlist, access_token)
                mock_spotify.create_playlist.assert_called_once_with(
                    hitlist.name, sentinel_list, access_token
                )

    def test_export_voters_to_csv_exports_valid_unicode_voters(self):
        now = datetime.datetime.now()
        hitlist = HitList.objects.create(
            name="Top 100 2026!",
            vote_start_date=now - datetime.timedelta(days=1),
            vote_end_date=now + datetime.timedelta(days=1),
        )
        VoteSubmission.objects.create(
            submitter_name="Alice",
            hit_list=hitlist,
            timestamp=now - datetime.timedelta(minutes=5),
        )
        VoteSubmission.objects.create(
            submitter_name="Ren\u00e9",
            hit_list=hitlist,
            timestamp=now - datetime.timedelta(minutes=3),
        )
        VoteSubmission.objects.create(
            submitter_name="Cheater",
            hit_list=hitlist,
            is_invalidated=True,
            timestamp=now - datetime.timedelta(minutes=1),
        )

        response = HitListService.export_voters_to_csv(hitlist)

        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertEqual(
            response["Content-Disposition"],
            'attachment; filename="stemmers-top-100-2026.csv"',
        )
        content = response.content.decode("utf-8")
        self.assertTrue(content.startswith("\ufeff"))
        rows = list(csv.reader(io.StringIO(content.lstrip("\ufeff"))))
        self.assertEqual(rows, [["Naam"], ["Alice"], ["Ren\u00e9"]])

    def test_export_voters_to_csv_empty_hitlist(self):
        now = datetime.datetime.now()
        hitlist = HitList.objects.create(
            name="Empty List",
            vote_start_date=now - datetime.timedelta(days=1),
            vote_end_date=now + datetime.timedelta(days=1),
        )

        response = HitListService.export_voters_to_csv(hitlist)
        content = response.content.decode("utf-8").lstrip("\ufeff")
        rows = list(csv.reader(io.StringIO(content)))
        self.assertEqual(rows, [["Naam"]])

    def test_get_track_edition_history_multi_edition_and_deltas(self):
        artist = Artist.objects.create(name="Queen")
        target = Track.objects.create(
            title="Bohemian Rhapsody", spotify_uri="spotify:track:br"
        )
        target.artists.add(artist)
        other = Track.objects.create(
            title="We Will Rock You", spotify_uri="spotify:track:wwry"
        )
        other.artists.add(artist)
        third = Track.objects.create(
            title="Radio Ga Ga", spotify_uri="spotify:track:rgg"
        )
        third.artists.add(artist)

        ed1 = HitList.objects.create(
            name="Edition 2024",
            vote_start_date=datetime.datetime(2024, 1, 1),
            vote_end_date=datetime.datetime(2024, 1, 10),
        )
        ed2 = HitList.objects.create(
            name="Edition 2025",
            vote_start_date=datetime.datetime(2025, 1, 1),
            vote_end_date=datetime.datetime(2025, 1, 10),
        )
        ed3 = HitList.objects.create(
            name="Edition 2026",
            vote_start_date=datetime.datetime(2026, 1, 1),
            vote_end_date=datetime.datetime(2026, 1, 10),
        )

        # 2024: other #1 (5), third #2 (4), target #3 (3)
        sub24 = VoteSubmission.objects.create(
            submitter_name="V1", hit_list=ed1
        )
        Vote.objects.create(track=other, submission=sub24, points=5)
        Vote.objects.create(track=third, submission=sub24, points=4)
        Vote.objects.create(track=target, submission=sub24, points=3)

        # 2025: target #1 (5), other #2 (4); invalidated vote ignored
        sub25 = VoteSubmission.objects.create(
            submitter_name="V2", hit_list=ed2
        )
        Vote.objects.create(track=target, submission=sub25, points=5)
        Vote.objects.create(track=other, submission=sub25, points=4)
        bad25 = VoteSubmission.objects.create(
            submitter_name="Bad", hit_list=ed2, is_invalidated=True
        )
        Vote.objects.create(track=other, submission=bad25, points=5)

        # 2026: other #1 (5), target #2 (3)
        sub26 = VoteSubmission.objects.create(
            submitter_name="V3", hit_list=ed3
        )
        Vote.objects.create(track=other, submission=sub26, points=5)
        Vote.objects.create(track=target, submission=sub26, points=3)

        history = HitListService.get_track_edition_history(target)

        # Returned newest-first
        self.assertEqual(
            [e.hitlist.name for e in history],
            [
                "Edition 2026",
                "Edition 2025",
                "Edition 2024",
            ],
        )

        # 2026: #2 of 2, dropped from #1 -> -1
        self.assertEqual(history[0].position, 2)
        self.assertEqual(history[0].total_tracks, 2)
        self.assertEqual(history[0].points, 3)
        self.assertEqual(history[0].vote_count, 1)
        self.assertEqual(history[0].position_change, -1)

        # 2025: #1 of 2, climbed from #3 -> +2
        self.assertEqual(history[1].position, 1)
        self.assertEqual(history[1].total_tracks, 2)
        self.assertEqual(history[1].points, 5)
        self.assertEqual(history[1].vote_count, 1)
        self.assertEqual(history[1].position_change, 2)

        # 2024: #3 of 3, debut -> None
        self.assertEqual(history[2].position, 3)
        self.assertEqual(history[2].total_tracks, 3)
        self.assertEqual(history[2].points, 3)
        self.assertEqual(history[2].vote_count, 1)
        self.assertIsNone(history[2].position_change)

    def test_get_track_edition_history_absent_edition_resets_delta(self):
        artist = Artist.objects.create(name="ABBA")
        track = Track.objects.create(
            title="Dancing Queen", spotify_uri="spotify:track:dq"
        )
        track.artists.add(artist)
        ed1 = HitList.objects.create(
            name="Ed 2024",
            vote_start_date=datetime.datetime(2024, 1, 1),
            vote_end_date=datetime.datetime(2024, 1, 10),
        )
        HitList.objects.create(
            name="Ed 2025",
            vote_start_date=datetime.datetime(2025, 1, 1),
            vote_end_date=datetime.datetime(2025, 1, 10),
        )
        ed3 = HitList.objects.create(
            name="Ed 2026",
            vote_start_date=datetime.datetime(2026, 1, 1),
            vote_end_date=datetime.datetime(2026, 1, 10),
        )
        sub1 = VoteSubmission.objects.create(submitter_name="A", hit_list=ed1)
        Vote.objects.create(track=track, submission=sub1, points=5)
        sub3 = VoteSubmission.objects.create(submitter_name="B", hit_list=ed3)
        Vote.objects.create(track=track, submission=sub3, points=4)

        history = HitListService.get_track_edition_history(track)
        self.assertEqual(history[0].position, 1)
        self.assertIsNone(history[0].position_change)
        self.assertIsNone(history[1].position)
        self.assertEqual(history[1].points, 0)
        self.assertEqual(history[2].position, 1)
        self.assertIsNone(history[2].position_change)
