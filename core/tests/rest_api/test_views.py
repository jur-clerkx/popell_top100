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
            },
        )
