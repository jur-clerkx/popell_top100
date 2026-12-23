from django.test import TestCase

from core.forms import MergeTracksForm, VoteSubmissionForm
from core.models.music import Artist, Track


class VoteSubmissionFormTests(TestCase):
    test_data = {
        "name": "Test User",
        "song_1": "spotify:track:4uUG5RXrOk84mYEfFvj3cK",
        "song_2": "spotify:track:6hgoYQDUcPyCz7LcTUHKxa",
        "song_3": "spotify:track:0QPRDC97rIQB3Jh3hrVJoH",
        "song_4": "spotify:track:1bgKMxPQU7JIZEhNsM1vFs",
        "song_5": "spotify:track:3rb0tMq42WfggucPm0HHkA",
    }

    def test_duplicate_song_entries(self):
        data = self.test_data.copy()
        data["song_1"] = data["song_2"]
        form = VoteSubmissionForm(data=data)
        self.assertEqual(1, len(form.non_field_errors()))
        self.assertEqual(
            "U kunt niet 2 of meerder keren op hetzelfde nummer stemmen.",
            form.non_field_errors()[0],
        )

        data = self.test_data.copy()
        data["song_2"] = data["song_3"]
        form = VoteSubmissionForm(data=data)
        self.assertEqual(1, len(form.non_field_errors()))
        self.assertEqual(
            "U kunt niet 2 of meerder keren op hetzelfde nummer stemmen.",
            form.non_field_errors()[0],
        )

        data = self.test_data.copy()
        data["song_3"] = data["song_4"]
        form = VoteSubmissionForm(data=data)
        self.assertEqual(1, len(form.non_field_errors()))
        self.assertEqual(
            "U kunt niet 2 of meerder keren op hetzelfde nummer stemmen.",
            form.non_field_errors()[0],
        )

        data = self.test_data.copy()
        data["song_4"] = data["song_5"]
        form = VoteSubmissionForm(data=data)
        self.assertEqual(1, len(form.non_field_errors()))
        self.assertEqual(
            "U kunt niet 2 of meerder keren op hetzelfde nummer stemmen.",
            form.non_field_errors()[0],
        )


class MergeTracksFormTests(TestCase):
    def setUp(self):
        self.artist = Artist.objects.create(name="Metallica")
        self.track_1 = Track.objects.create(
            title="One", spotify_uri="spotify:track:one1"
        )
        self.track_1.artists.add(self.artist)
        self.track_2 = Track.objects.create(
            title="One (Remastered)", spotify_uri="spotify:track:one2"
        )
        self.track_2.artists.add(self.artist)

    def test_rejects_identical_tracks(self):
        form = MergeTracksForm(
            data={
                "merge_from": str(self.track_1.id),
                "merge_to": str(self.track_1.id),
            }
        )
        self.assertFalse(form.is_valid())
        self.assertEqual(
            "Selecteer 2 verschillende nummers om samen te voegen!",
            form.non_field_errors()[0],
        )

    def test_missing_fields_do_not_raise_key_error(self):
        form = MergeTracksForm(data={})
        self.assertFalse(form.is_valid())
        self.assertIn("merge_from", form.errors)
        self.assertIn("merge_to", form.errors)

    def test_save_merges_tracks_and_returns_tuple(self):
        form = MergeTracksForm(
            data={
                "merge_from": str(self.track_1.id),
                "merge_to": str(self.track_2.id),
            }
        )
        self.assertTrue(form.is_valid(), form.errors)
        from_track, to_track, moved_votes = form.save()
        self.assertEqual(from_track.title, "One")
        self.assertEqual(to_track.id, self.track_2.id)
        self.assertEqual(moved_votes, 0)
        self.assertFalse(Track.objects.filter(id=self.track_1.id).exists())
