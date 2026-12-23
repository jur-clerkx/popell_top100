from datetime import datetime, timedelta

from django.test import TestCase

from core.models.music import Artist, Track
from core.models.voting import HitList, Vote, VoteSubmission
from core.services.music import SimilarTrackService


class TestSimilarTrackService(TestCase):
    def setUp(self):
        now = datetime.now()
        self.hitlist_1 = HitList.objects.create(
            name="List 2025",
            vote_start_date=now - timedelta(days=2),
            vote_end_date=now + timedelta(days=2),
        )
        self.hitlist_2 = HitList.objects.create(
            name="List 2026",
            vote_start_date=now - timedelta(days=1),
            vote_end_date=now + timedelta(days=3),
        )

    def _create_track(
        self,
        title: str,
        artist_names: list[str],
        spotify_uri: str | None = None,
        is_non_spotify: bool = False,
        spotify_url: str | None = None,
        image_url: str | None = None,
    ) -> Track:
        track = Track.objects.create(
            title=title,
            spotify_uri=spotify_uri,
            is_non_spotify=is_non_spotify,
            spotify_url=spotify_url,
            image_url=image_url,
        )
        for name in artist_names:
            artist, _ = Artist.objects.get_or_create(
                name=name, defaults={"is_non_spotify": is_non_spotify}
            )
            track.artists.add(artist)
        return track

    def _add_vote(
        self, track: Track, hitlist: HitList, submitter: str = "Voter"
    ) -> Vote:
        submission = VoteSubmission.objects.create(
            submitter_name=submitter, hit_list=hitlist
        )
        return Vote.objects.create(
            track=track, submission=submission, points=5
        )

    def test_exact_duplicate_different_spotify_uris(self):
        t1 = self._create_track(
            "Let It Be",
            ["The Beatles"],
            spotify_uri="spotify:track:aaa",
            spotify_url="https://open.spotify.com/track/aaa",
        )
        t2 = self._create_track(
            "Let It Be",
            ["The Beatles"],
            spotify_uri="spotify:track:bbb",
            spotify_url="https://open.spotify.com/track/bbb",
        )

        results = SimilarTrackService.get_similar_tracks()

        self.assertEqual(len(results), 1)
        match = results[0]
        self.assertEqual(match.score, 100)
        self.assertEqual(match.reason, "Exacte titel & artiest")
        self.assertEqual({match.track_a.id, match.track_b.id}, {t1.id, t2.id})

    def test_spotify_preferred_over_non_spotify(self):
        spotify_track = self._create_track(
            "Thunderstruck",
            ["AC/DC"],
            spotify_uri="spotify:track:acdc1",
            spotify_url="https://open.spotify.com/track/acdc1",
            is_non_spotify=False,
        )
        custom_track = self._create_track(
            "Thunderstruck",
            ["AC/DC"],
            is_non_spotify=True,
        )
        self._add_vote(custom_track, self.hitlist_1, "Voter 1")
        self._add_vote(custom_track, self.hitlist_1, "Voter 2")

        results = SimilarTrackService.get_similar_tracks()

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].recommended_keep, spotify_track)
        self.assertEqual(results[0].recommended_remove, custom_track)

    def test_remaster_and_edition_suffixes_match_high(self):
        t1 = self._create_track(
            "One", ["Metallica"], spotify_uri="spotify:track:one1"
        )
        t2 = self._create_track(
            "One (Remastered)",
            ["Metallica"],
            spotify_uri="spotify:track:one2",
        )
        t3 = self._create_track(
            "Let It Be", ["The Beatles"], spotify_uri="spotify:track:lib1"
        )
        t4 = self._create_track(
            "Let It Be - Remastered 2009",
            ["The Beatles"],
            spotify_uri="spotify:track:lib2",
        )

        results = SimilarTrackService.get_similar_tracks()

        pairs = {frozenset([m.track_a.id, m.track_b.id]): m for m in results}
        self.assertIn(frozenset([t1.id, t2.id]), pairs)
        self.assertEqual(
            pairs[frozenset([t1.id, t2.id])].reason, "Remaster / editie"
        )
        self.assertGreaterEqual(pairs[frozenset([t1.id, t2.id])].score, 95)

        self.assertIn(frozenset([t3.id, t4.id]), pairs)
        self.assertEqual(
            pairs[frozenset([t3.id, t4.id])].reason, "Remaster / editie"
        )
        self.assertGreaterEqual(pairs[frozenset([t3.id, t4.id])].score, 95)

    def test_genuine_title_parentheses_preserved(self):
        self._create_track(
            "Gimme! Gimme! Gimme! (A Man After Midnight)",
            ["ABBA"],
            spotify_uri="spotify:track:abba1",
        )
        self._create_track(
            "Gimme! Gimme! Gimme!",
            ["ABBA"],
            spotify_uri="spotify:track:abba2",
        )
        t3 = self._create_track(
            "Hello World (Part 2)",
            ["Example Band"],
            spotify_uri="spotify:track:ex1",
        )
        t4 = self._create_track(
            "Hello World",
            ["Example Band"],
            spotify_uri="spotify:track:ex2",
        )

        results = SimilarTrackService.get_similar_tracks()

        # Genuine long subtitle isn't falsely stripped as an edition suffix
        self.assertEqual(len(results), 1)
        self.assertEqual(
            {results[0].track_a.id, results[0].track_b.id}, {t3.id, t4.id}
        )
        self.assertNotEqual(results[0].reason, "Remaster / editie")

    def test_unicode_smart_quotes_and_diacritics_normalized(self):
        t1 = self._create_track(
            "By a Monster\u2019s Hand",
            ["Volbeat"],
            spotify_uri="spotify:track:v1",
        )
        t2 = self._create_track(
            "By a Monster's Hand",
            ["Volbeat"],
            spotify_uri="spotify:track:v2",
        )
        t3 = self._create_track(
            "Bloed, Zweet en Tranen",
            ["Andr\u00e9 Hazes"],
            spotify_uri="spotify:track:ah1",
        )
        t4 = self._create_track(
            "Bloed Zweet en Tranen",
            ["Andre Hazes"],
            spotify_uri="spotify:track:ah2",
        )

        results = SimilarTrackService.get_similar_tracks()
        pairs = {frozenset([m.track_a.id, m.track_b.id]): m for m in results}

        self.assertEqual(pairs[frozenset([t1.id, t2.id])].score, 100)
        self.assertEqual(pairs[frozenset([t3.id, t4.id])].score, 100)

    def test_multi_artist_feat_match(self):
        self._create_track(
            "Under Pressure",
            ["Queen", "David Bowie"],
            spotify_uri="spotify:track:up1",
        )
        self._create_track(
            "Under Pressure (feat. David Bowie)",
            ["Queen"],
            spotify_uri="spotify:track:up2",
        )

        results = SimilarTrackService.get_similar_tracks()

        self.assertEqual(len(results), 1)
        self.assertGreaterEqual(results[0].artist_score, 90)
        self.assertEqual(results[0].reason, "Remaster / editie")

    def test_live_and_remix_variants_labeled_and_penalized(self):
        self._create_track(
            "Bohemian Rhapsody",
            ["Queen"],
            spotify_uri="spotify:track:q1",
        )
        self._create_track(
            "Bohemian Rhapsody (Remastered)",
            ["Queen"],
            spotify_uri="spotify:track:q2",
        )
        self._create_track(
            "Bohemian Rhapsody - Live",
            ["Queen"],
            spotify_uri="spotify:track:q3",
        )

        results = SimilarTrackService.get_similar_tracks()
        self.assertGreaterEqual(len(results), 2)

        remaster_match = next(
            m for m in results if m.reason == "Remaster / editie"
        )
        live_match = next(
            m for m in results if m.reason == "Andere versie (live / remix)"
        )
        self.assertGreater(remaster_match.score, live_match.score)

    def test_different_songs_same_long_artist_rejected(self):
        self._create_track(
            "Run",
            ["Red Hot Chili Peppers"],
            spotify_uri="spotify:track:rhcp1",
        )
        self._create_track(
            "Can't Stop",
            ["Red Hot Chili Peppers"],
            spotify_uri="spotify:track:rhcp2",
        )

        results = SimilarTrackService.get_similar_tracks(threshold=65)
        self.assertEqual(results, [])

    def test_no_symmetric_duplicates_returned(self):
        self._create_track(
            "Highway to Hell",
            ["AC/DC"],
            spotify_uri="spotify:track:hth1",
        )
        self._create_track(
            "Highway to Hell (Remastered)",
            ["AC/DC"],
            spotify_uri="spotify:track:hth2",
        )

        results = SimilarTrackService.get_similar_tracks()
        self.assertEqual(len(results), 1)

    def test_sorting_by_score_then_combined_votes(self):
        # Exact pair with low votes
        a1 = self._create_track(
            "Yesterday", ["The Beatles"], spotify_uri="spotify:track:a1"
        )
        self._create_track(
            "Yesterday", ["The Beatles"], spotify_uri="spotify:track:a2"
        )
        # Exact pair with high votes
        b1 = self._create_track(
            "Thunderstruck", ["AC/DC"], spotify_uri="spotify:track:b1"
        )
        self._create_track(
            "Thunderstruck", ["AC/DC"], spotify_uri="spotify:track:b2"
        )
        # Remaster pair (score < 100)
        self._create_track("Africa", ["Toto"], spotify_uri="spotify:track:c1")
        self._create_track(
            "Africa (Remastered)", ["Toto"], spotify_uri="spotify:track:c2"
        )

        self._add_vote(b1, self.hitlist_1, "V1")
        self._add_vote(b1, self.hitlist_1, "V2")
        self._add_vote(a1, self.hitlist_1, "V3")

        results = SimilarTrackService.get_similar_tracks()
        self.assertEqual(len(results), 3)
        self.assertEqual(results[0].score, 100)
        self.assertEqual(results[0].recommended_keep, b1)
        self.assertEqual(results[1].score, 100)
        self.assertEqual(results[1].recommended_keep, a1)
        self.assertLess(results[2].score, 100)

    def test_recommended_keep_prefers_more_votes_for_spotify_tracks(self):
        low = self._create_track(
            "Noodgeval", ["Goldband"], spotify_uri="spotify:track:g1"
        )
        high = self._create_track(
            "Noodgeval", ["Goldband"], spotify_uri="spotify:track:g2"
        )
        self._add_vote(low, self.hitlist_1, "V1")
        self._add_vote(high, self.hitlist_1, "V2")
        self._add_vote(high, self.hitlist_1, "V3")

        results = SimilarTrackService.get_similar_tracks()
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].recommended_keep, high)
        self.assertEqual(results[0].keep_votes, 2)
        self.assertEqual(results[0].remove_votes, 1)

    def test_scope_and_threshold_filtering(self):
        u1 = self._create_track(
            "Unvoted Song", ["Alpha Band"], spotify_uri="spotify:track:u1"
        )
        self._create_track(
            "Unvoted Song", ["Alpha Band"], spotify_uri="spotify:track:u2"
        )

        h1_a = self._create_track(
            "Highway Star", ["Deep Purple"], spotify_uri="spotify:track:h1a"
        )
        h1_b = self._create_track(
            "Highway Star", ["Deep Purple"], spotify_uri="spotify:track:h1b"
        )
        self._add_vote(h1_a, self.hitlist_1, "V1")
        self._add_vote(h1_b, self.hitlist_1, "V2")

        h2_a = self._create_track(
            "Noodgeval", ["Goldband"], spotify_uri="spotify:track:h2a"
        )
        h2_b = self._create_track(
            "Noodgeval", ["Goldband"], spotify_uri="spotify:track:h2b"
        )
        self._add_vote(h2_a, self.hitlist_2, "V3")
        self._add_vote(h2_b, self.hitlist_2, "V4")

        self.assertEqual(
            len(SimilarTrackService.get_similar_tracks(scope="all")), 3
        )
        self.assertEqual(
            len(SimilarTrackService.get_similar_tracks(scope="voted")), 2
        )
        current_results = SimilarTrackService.get_similar_tracks(
            scope="current", hitlist=self.hitlist_1
        )
        self.assertEqual(len(current_results), 1)
        self.assertEqual(
            {current_results[0].track_a.id, current_results[0].track_b.id},
            {h1_a.id, h1_b.id},
        )
        self.assertNotIn(
            u1.id,
            {current_results[0].track_a.id, current_results[0].track_b.id},
        )

        # Threshold filter excludes lower-scoring pairs
        self._create_track(
            "Something Else", ["Other"], spotify_uri="spotify:track:se1"
        )
        self._create_track(
            "Something Elses", ["Other"], spotify_uri="spotify:track:se2"
        )
        self.assertEqual(
            len(SimilarTrackService.get_similar_tracks(threshold=100)), 3
        )

    def test_empty_and_single_track_return_empty_list(self):
        self.assertEqual(SimilarTrackService.get_similar_tracks(), [])
        self._create_track(
            "Only Track", ["Only Artist"], spotify_uri="spotify:track:only"
        )
        self.assertEqual(SimilarTrackService.get_similar_tracks(), [])

    def test_no_n_plus_one_queries(self):
        for idx in range(5):
            self._create_track(
                f"Track {idx}",
                [f"Artist {idx}"],
                spotify_uri=f"spotify:track:q{idx}",
            )

        with self.assertNumQueries(2):
            SimilarTrackService.get_similar_tracks()
