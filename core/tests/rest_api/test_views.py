import datetime

from django.test import TestCase
from django.urls import reverse

from core.models.music import Artist, Track
from core.models.voting import HitList, Vote, VoteSubmission


class TrackStatsGetViewTest(TestCase):
    def setUp(self):
        self.hitlist_2026 = HitList.objects.create(
            name="Top 100 2026",
            vote_start_date=datetime.datetime(2026, 11, 1, 0, 0, 0),
            vote_end_date=datetime.datetime(2026, 12, 25, 0, 0, 0),
        )
        self.u2 = Artist.objects.create(name="U2")
        self.metallica = Artist.objects.create(name="Metallica")

        self.track_u2 = Track.objects.create(
            id="08c87415-692a-45ee-8b16-8975511e1a07",
            title="One",
            spotify_uri="spotify:track:u2_one",
        )
        self.track_u2.artists.add(self.u2)

        self.track_metallica = Track.objects.create(
            id="8aa7e5a7-c25c-4b5d-9ec0-af3974bb720c",
            title="One",
            spotify_uri="spotify:track:5IX4TbIR5mMHGE4wiWwKW0",
        )
        self.track_metallica.artists.add(self.metallica)

        submission = VoteSubmission.objects.create(
            submitter_name="Mieppie",
            hit_list=self.hitlist_2026,
        )
        Vote.objects.create(
            track=self.track_metallica,
            submission=submission,
            points=3,
        )

    def test_should_return_stats_for_matching_artist_when_uri_missing(self):
        url = reverse("api:track-stats")
        response = self.client.get(
            url,
            {
                "title": "One",
                "artist": "Metallica",
                "spotify_uri": "spotify:track:unknown",
                "year": "2026",
                "format": "json",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "track": "One - Metallica",
                "position": 1,
                "points": 3,
                "number_of_votes": 1,
                "voters": [{"submitter_name": "Mieppie"}],
                "other_editions": [],
            },
        )

    def test_should_return_404_when_artist_does_not_match(self):
        url = reverse("api:track-stats")
        response = self.client.get(
            url,
            {
                "title": "One",
                "artist": "Queen",
                "spotify_uri": "spotify:track:unknown",
                "year": "2026",
                "format": "json",
            },
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"error": "Track not found!"})

    def test_should_return_stats_for_remastered_track_when_uri_missing(self):
        queen = Artist.objects.create(name="Queen")
        bohemian = Track.objects.create(
            title="Bohemian Rhapsody - Remastered 2011",
            spotify_uri="spotify:track:4u7EnebtmKWzUH433cf5Qv",
        )
        bohemian.artists.add(queen)
        submission = VoteSubmission.objects.create(
            submitter_name="Voter",
            hit_list=self.hitlist_2026,
        )
        Vote.objects.create(
            track=bohemian,
            submission=submission,
            points=5,
        )

        url = reverse("api:track-stats")
        response = self.client.get(
            url,
            {
                "title": "Bohemian Rhapsody",
                "artist": "Queen",
                "spotify_uri": "spotify:track:unknown",
                "year": "2026",
                "format": "json",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "track": "Bohemian Rhapsody - Remastered 2011 - Queen",
                "position": 1,
                "points": 5,
                "number_of_votes": 1,
                "voters": [{"submitter_name": "Voter"}],
                "other_editions": [],
            },
        )

    def test_should_include_other_editions_stats(self):
        hitlist_2023 = HitList.objects.create(
            name="Top 100 2023",
            vote_start_date=datetime.datetime(2023, 10, 1, 0, 0, 0),
            vote_end_date=datetime.datetime(2023, 12, 25, 0, 0, 0),
        )
        hitlist_2024 = HitList.objects.create(
            name="Top 100 2024",
            vote_start_date=datetime.datetime(2024, 12, 1, 0, 0, 0),
            vote_end_date=datetime.datetime(2024, 12, 25, 0, 0, 0),
        )
        hitlist_2025 = HitList.objects.create(
            name="Top 100 2025",
            vote_start_date=datetime.datetime(2025, 11, 1, 0, 0, 0),
            vote_end_date=datetime.datetime(2025, 12, 25, 0, 0, 0),
        )

        # 2023: Metallica ranked 2nd of 2 (position_change=None)
        sub_2023_a = VoteSubmission.objects.create(
            submitter_name="Voter A", hit_list=hitlist_2023
        )
        Vote.objects.create(
            track=self.track_u2, submission=sub_2023_a, points=5
        )
        sub_2023_b = VoteSubmission.objects.create(
            submitter_name="Voter B", hit_list=hitlist_2023
        )
        Vote.objects.create(
            track=self.track_metallica, submission=sub_2023_b, points=2
        )

        # 2024: Metallica ranked 1st of 2 (position_change=2 - 1 = 1)
        sub_2024_a = VoteSubmission.objects.create(
            submitter_name="Voter A", hit_list=hitlist_2024
        )
        Vote.objects.create(
            track=self.track_metallica, submission=sub_2024_a, points=5
        )
        sub_2024_b = VoteSubmission.objects.create(
            submitter_name="Voter B", hit_list=hitlist_2024
        )
        Vote.objects.create(
            track=self.track_u2, submission=sub_2024_b, points=1
        )

        # 2025: Metallica absent (only U2 voted)
        sub_2025 = VoteSubmission.objects.create(
            submitter_name="Voter C", hit_list=hitlist_2025
        )
        Vote.objects.create(track=self.track_u2, submission=sub_2025, points=4)

        url = reverse("api:track-stats")
        response = self.client.get(
            url,
            {
                "title": "One",
                "artist": "Metallica",
                "spotify_uri": "spotify:track:5IX4TbIR5mMHGE4wiWwKW0",
                "year": "2026",
                "format": "json",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["other_editions"],
            [
                {
                    "edition": "Top 100 2025",
                    "year": 2025,
                    "position": None,
                    "total_tracks": 1,
                    "position_change": None,
                    "points": 0,
                    "number_of_votes": 0,
                },
                {
                    "edition": "Top 100 2024",
                    "year": 2024,
                    "position": 1,
                    "total_tracks": 2,
                    "position_change": 1,
                    "points": 5,
                    "number_of_votes": 1,
                },
                {
                    "edition": "Top 100 2023",
                    "year": 2023,
                    "position": 2,
                    "total_tracks": 2,
                    "position_change": None,
                    "points": 2,
                    "number_of_votes": 1,
                },
            ],
        )
