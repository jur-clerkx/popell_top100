from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch
from django.test import TestCase

from core.models.music import Artist, Track
from core.models.voting import HitList, Vote, VoteSubmission
from core.services.music import TrackService


def _mock_artist(uri: str):
    artist = MagicMock()
    artist.id = uri
    artist.name = f"Artist {uri}"
    artist.spotify_url = f"https://open.spotify.com/artist/{uri}"
    return artist


def _mock_track(uri: str):
    track = MagicMock()
    track.id = uri
    track.track_name = f"Track {uri}"
    track.spotify_url = f"https://open.spotify.com/track/{uri}"
    track.preview_url = f"https://p.scdn.co/mp3-preview/{uri}"
    track.image = f"https://i.scdn.co/image/{uri}"
    track.track_artists = [_mock_artist(f"spotify:artist:{uri}")]
    return track


class TrackServiceTests(TestCase):
    def test_create_track_with_incorrect_spotify_uri(self):
        with self.assertRaises(Exception):
            TrackService.get_or_create_song_by_uri("incorrect_uri")
        self.assertEqual(
            0, Track.objects.count(), "Track shouldn't be created!"
        )

    @patch("core.spotify.spotify.get_artist_by_uri", side_effect=_mock_artist)
    @patch("core.spotify.spotify.get_track_by_uri", side_effect=_mock_track)
    def test_create_track_correct_spotify_uri(
        self, _mock_get_track_by_uri, _mock_get_artist_by_uri
    ):
        TrackService.get_or_create_song_by_uri(
            "spotify:track:4uUG5RXrOk84mYEfFvj3cK"
        )
        self.assertEqual(
            1, Track.objects.count(), "Track should be saved to database!"
        )
        TrackService.get_or_create_song_by_uri(
            "spotify:track:6hgoYQDUcPyCz7LcTUHKxa"
        )
        self.assertEqual(
            2, Track.objects.count(), "Track should be saved to database!"
        )

    @patch("core.spotify.spotify.get_artist_by_uri", side_effect=_mock_artist)
    @patch("core.spotify.spotify.get_track_by_uri", side_effect=_mock_track)
    def test_track_is_only_created_once(
        self, _mock_get_track_by_uri, _mock_get_artist_by_uri
    ):
        TrackService.get_or_create_song_by_uri(
            "spotify:track:4uUG5RXrOk84mYEfFvj3cK"
        )
        self.assertEqual(
            1, Track.objects.count(), "Track should be saved to database!"
        )
        TrackService.get_or_create_song_by_uri(
            "spotify:track:6hgoYQDUcPyCz7LcTUHKxa"
        )
        self.assertEqual(
            2, Track.objects.count(), "Track should be saved to database!"
        )

        TrackService.get_or_create_song_by_uri(
            "spotify:track:4uUG5RXrOk84mYEfFvj3cK"
        )
        TrackService.get_or_create_song_by_uri(
            "spotify:track:6hgoYQDUcPyCz7LcTUHKxa"
        )
        self.assertEqual(
            2, Track.objects.count(), "Tracks shouldn't be duplicated"
        )

    @patch("core.spotify.spotify.get_track_by_uri")
    def test_song_with_different_spotify_uri_but_same_title_wont_duplicate(
        self, mock_get_track_by_uri
    ):
        # Create track with specific title and artists
        artist1 = Artist.objects.create(
            name="Artist 1",
            spotify_uri="spotify:artist:1",
            is_non_spotify=False,
        )
        artist2 = Artist.objects.create(
            name="Artist 2",
            spotify_uri="spotify:artist:2",
            is_non_spotify=False,
        )
        track = Track.objects.create(
            title="Track 1",
            spotify_uri="spotify:track:1",
            is_non_spotify=False,
        )
        track.artists.add(artist1)
        track.artists.add(artist2)
        track.save()

        # Mock the spotify response to return a track with the same title and artists but different URI
        mock_track = MagicMock()
        mock_track.id = "spotify:track:differenturi1234567890"
        mock_track.track_name = "Track 1"
        mock_track.spotify_url = (
            "https://open.spotify.com/track/differenturi1234567890"
        )
        mock_track.preview_url = "https://p.scdn.co/mp3-preview/differenturi"
        mock_track.image = "https://i.scdn.co/image/differenturi"
        mock_track.track_artists = [
            MagicMock(
                id="spotify:artist:1",
                name="Artist 1",
                spotify_url="https://open.spotify.com/artist/1",
            ),
            MagicMock(
                id="spotify:artist:2",
                name="Artist 2",
                spotify_url="https://open.spotify.com/artist/2",
            ),
        ]
        mock_get_track_by_uri.return_value = mock_track

        TrackService.get_or_create_song_by_uri(
            "spotify:track:differenturi1234567890"
        )
        self.assertEqual(
            1, Track.objects.count(), "Track should not be duplicated!"
        )

    def test_merge_tracks_moves_votes_deletes_source_and_returns_count(self):
        artist = Artist.objects.create(name="Queen", is_non_spotify=False)
        from_track = Track.objects.create(
            title="Bohemian Rhapsody",
            spotify_uri="spotify:track:old",
            is_non_spotify=False,
        )
        from_track.artists.add(artist)
        to_track = Track.objects.create(
            title="Bohemian Rhapsody",
            spotify_uri="spotify:track:new",
            is_non_spotify=False,
        )
        to_track.artists.add(artist)

        now = datetime.now()
        hitlist = HitList.objects.create(
            name="Merge List",
            vote_start_date=now - timedelta(days=1),
            vote_end_date=now + timedelta(days=1),
        )
        sub1 = VoteSubmission.objects.create(
            submitter_name="Alice", hit_list=hitlist
        )
        sub2 = VoteSubmission.objects.create(
            submitter_name="Bob", hit_list=hitlist
        )
        Vote.objects.create(track=from_track, submission=sub1, points=5)
        Vote.objects.create(track=from_track, submission=sub2, points=3)

        moved_votes = TrackService.merge_tracks(from_track.id, to_track.id)

        self.assertEqual(moved_votes, 2)
        self.assertFalse(Track.objects.filter(id=from_track.id).exists())
        self.assertEqual(Vote.objects.filter(track=to_track).count(), 2)

    def test_merge_tracks_same_id_raises_value_error(self):
        track = Track.objects.create(
            title="Solo", spotify_uri="spotify:track:solo"
        )
        with self.assertRaises(ValueError):
            TrackService.merge_tracks(track.id, track.id)
