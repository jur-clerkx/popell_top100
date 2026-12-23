from django.test import TestCase

from core.models.music import Artist, Track


class TrackModelTest(TestCase):
    def setUp(self):
        self.a1 = Artist.objects.create(name="Artist One")
        self.a2 = Artist.objects.create(name="Artist Two")

    def test_should_return_artist_and_title_in_full_track_string(self):
        track = Track.objects.create(title="My Song")
        track.artists.add(self.a1, self.a2)

        self.assertEqual(
            track.full_track_string, "My Song - Artist One, Artist Two"
        )

    def test_should_return_full_track_string_without_non_spotify_marker_as_string_representation_for_spotify_track(
        self,
    ):
        track = Track.objects.create(title="My Song")
        track.artists.add(self.a1, self.a2)

        self.assertEqual(str(track), "My Song - Artist One, Artist Two")

    def test_should_return_full_track_string_with_non_spotify_marker_as_string_representation_for_non_spotify_track(
        self,
    ):
        track = Track.objects.create(title="My Song", is_non_spotify=True)
        track.artists.add(self.a1, self.a2)
        self.assertEqual(
            str(track), "My Song - Artist One, Artist Two (Non Spotify)"
        )

    def test_should_return_non_if_no_uri_or_title_provided(self):
        result = Track.find_by_uri_or_title(None, None)
        self.assertIsNone(result)

    def test_should_return_track_by_spotify_uri_first(self):
        t_uri = Track.objects.create(
            title="URI Song", spotify_uri="spotify:track:123"
        )
        Track.objects.create(title="URI Song duplicate")

        found_by_uri = Track.find_by_uri_or_title(
            "spotify:track:123", "URI Song duplicate"
        )
        self.assertIsNotNone(found_by_uri)
        self.assertEqual(found_by_uri.id, t_uri.id)

    def test_should_return_track_by_title_if_no_uri_match(self):
        t_title = Track.objects.create(title="Only Title Song")

        found_by_title = Track.find_by_uri_or_title(
            "spotify:track:nonexistent", "Only Title Song"
        )
        self.assertIsNotNone(found_by_title)
        self.assertEqual(found_by_title.id, t_title.id)

    def test_should_disambiguate_duplicate_titles_by_artist(self):
        u2 = Artist.objects.create(name="U2")
        metallica = Artist.objects.create(name="Metallica")
        t_u2 = Track.objects.create(
            title="One", spotify_uri="spotify:track:u2_one"
        )
        t_u2.artists.add(u2)
        t_metallica = Track.objects.create(
            title="One", spotify_uri="spotify:track:metallica_one"
        )
        t_metallica.artists.add(metallica)

        found = Track.find_by_uri_or_title(
            "spotify:track:unknown", "one", "metallica"
        )
        self.assertIsNotNone(found)
        self.assertEqual(found.id, t_metallica.id)

    def test_should_return_none_when_artist_does_not_match(self):
        u2 = Artist.objects.create(name="U2")
        t_u2 = Track.objects.create(
            title="One", spotify_uri="spotify:track:u2_one"
        )
        t_u2.artists.add(u2)

        found = Track.find_by_uri_or_title(
            "spotify:track:unknown", "One", "Metallica"
        )
        self.assertIsNone(found)

    def test_should_match_multi_artist_tracks(self):
        t_multi = Track.objects.create(
            title="Collab Song", spotify_uri="spotify:track:collab"
        )
        t_multi.artists.add(self.a1, self.a2)

        found_exact = Track.find_by_uri_or_title(
            "spotify:track:unknown",
            "Collab Song",
            "Artist One, Artist Two",
        )
        found_reversed = Track.find_by_uri_or_title(
            "spotify:track:unknown",
            "Collab Song",
            "Artist Two, Artist One",
        )
        found_single = Track.find_by_uri_or_title(
            "spotify:track:unknown",
            "Collab Song",
            "Artist Two",
        )
        self.assertEqual(found_exact.id, t_multi.id)
        self.assertEqual(found_reversed.id, t_multi.id)
        self.assertEqual(found_single.id, t_multi.id)

    def test_should_match_remastered_track_with_regular_title(self):
        queen = Artist.objects.create(name="Queen")
        track = Track.objects.create(
            title="Bohemian Rhapsody - Remastered 2011",
            spotify_uri="spotify:track:bohemian_remaster",
        )
        track.artists.add(queen)

        found = Track.find_by_uri_or_title(
            "spotify:track:unknown", "Bohemian Rhapsody", "Queen"
        )
        self.assertIsNotNone(found)
        self.assertEqual(found.id, track.id)

    def test_should_match_regular_track_with_remastered_query_title(self):
        metallica = Artist.objects.create(name="Metallica")
        track = Track.objects.create(
            title="One", spotify_uri="spotify:track:metallica_one"
        )
        track.artists.add(metallica)

        found = Track.find_by_uri_or_title(
            "spotify:track:unknown", "One (Remastered)", "Metallica"
        )
        self.assertIsNotNone(found)
        self.assertEqual(found.id, track.id)

    def test_should_match_different_remaster_years(self):
        sabbath = Artist.objects.create(name="Black Sabbath")
        track = Track.objects.create(
            title="Paranoid - 2009 Remaster",
            spotify_uri="spotify:track:paranoid_2009",
        )
        track.artists.add(sabbath)

        found = Track.find_by_uri_or_title(
            "spotify:track:unknown",
            "Paranoid - 2012 Remaster",
            "Black Sabbath",
        )
        self.assertIsNotNone(found)
        self.assertEqual(found.id, track.id)

    def test_should_not_match_live_track_for_studio_query(self):
        queen = Artist.objects.create(name="Queen")
        live_track = Track.objects.create(
            title="Love of My Life - Live At Wembley Stadium / July 1986",
            spotify_uri="spotify:track:loml_live",
        )
        live_track.artists.add(queen)

        self.assertIsNone(
            Track.find_by_uri_or_title(
                "spotify:track:unknown", "Love of My Life", "Queen"
            )
        )

        studio_track = Track.objects.create(
            title="Love Of My Life - Remastered 2011",
            spotify_uri="spotify:track:loml_studio",
        )
        studio_track.artists.add(queen)

        found = Track.find_by_uri_or_title(
            "spotify:track:unknown", "Love of My Life", "Queen"
        )
        self.assertIsNotNone(found)
        self.assertEqual(found.id, studio_track.id)

    def test_should_prefer_matching_artist_remaster_over_other_exact_title(
        self,
    ):
        u2 = Artist.objects.create(name="U2")
        metallica = Artist.objects.create(name="Metallica")
        t_u2 = Track.objects.create(
            title="One", spotify_uri="spotify:track:u2_one"
        )
        t_u2.artists.add(u2)
        t_metallica = Track.objects.create(
            title="One - Remastered",
            spotify_uri="spotify:track:metallica_one_remastered",
        )
        t_metallica.artists.add(metallica)

        found = Track.find_by_uri_or_title(
            "spotify:track:unknown", "One", "Metallica"
        )
        self.assertIsNotNone(found)
        self.assertEqual(found.id, t_metallica.id)

    def test_should_normalize_diacritics_in_artist_and_title(self):
        queensryche = Artist.objects.create(name="Queensrÿche")
        track = Track.objects.create(
            title="Silent Lucidity - Remastered 2003",
            spotify_uri="spotify:track:silent_lucidity",
        )
        track.artists.add(queensryche)

        found = Track.find_by_uri_or_title(
            "spotify:track:unknown", "Silent Lucidity", "Queensryche"
        )
        self.assertIsNotNone(found)
        self.assertEqual(found.id, track.id)
