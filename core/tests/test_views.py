from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.db import OperationalError
from django.test import TestCase, RequestFactory
from django.urls import reverse
from datetime import datetime, timedelta
from urllib.parse import urlencode

from core.models.music import Artist, Track
from core.models.voting import HitList, Vote, VoteSubmission
from core.views.voting import IndexView, VoteView


def get_hit_list():
    yesterday = datetime.now() - timedelta(days=1)
    tomorrow = datetime.now() + timedelta(days=1)
    hitlist = HitList.objects.create(
        name="Test list",
        vote_start_date=yesterday,
        vote_end_date=tomorrow,
    )
    return hitlist


def get_closed_hit_list():
    hitlist = get_hit_list()
    hitlist.is_closed = True
    hitlist.save()
    return hitlist


def get_passed_hitlist():
    hitlist = get_hit_list()
    passed_time = datetime.now() - timedelta(hours=4)
    hitlist.vote_end_date = passed_time
    hitlist.save()
    return hitlist


class IndexViewTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.url = reverse("core:index")

    def test_no_hitlist_available(self):
        request = self.factory.get(self.url)
        request.user = AnonymousUser()

        response = IndexView.as_view()(request)
        self.assertRedirects(
            response, reverse("core:closed"), fetch_redirect_response=False
        )

    def test_hitlist_available(self):
        request = self.factory.get(self.url)
        request.user = AnonymousUser()
        hitlist = get_hit_list()
        response = IndexView.as_view()(request)
        self.assertInHTML(
            "<h1>" + hitlist.name + "</h1>", response.rendered_content
        )

    def test_hitlist_closed(self):
        request = self.factory.get(self.url)
        request.user = AnonymousUser()
        get_closed_hit_list()
        response = IndexView.as_view()(request)
        self.assertRedirects(
            response, reverse("core:closed"), fetch_redirect_response=False
        )

    def test_hitlist_passed(self):
        request = self.factory.get(self.url)
        request.user = AnonymousUser()
        get_passed_hitlist()
        response = IndexView.as_view()(request)
        self.assertRedirects(
            response, reverse("core:closed"), fetch_redirect_response=False
        )


class VoteViewTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.url = reverse("core:vote")

    def test_no_hitlist_available(self):
        request = self.factory.get(self.url)
        request.user = AnonymousUser()

        response = VoteView.as_view()(request)
        self.assertRedirects(
            response, reverse("core:closed"), fetch_redirect_response=False
        )

    def test_hitlist_available(self):
        request = self.factory.get(self.url)
        request.user = AnonymousUser()
        hitlist = get_hit_list()
        response = VoteView.as_view()(request)
        self.assertInHTML(
            "<h2>" + hitlist.name + " stemformulier</h2>",
            response.content.decode("utf-8"),
        )

    def test_hitlist_closed(self):
        request = self.factory.get(self.url)
        request.user = AnonymousUser()
        get_closed_hit_list()
        response = VoteView.as_view()(request)
        self.assertRedirects(
            response, reverse("core:closed"), fetch_redirect_response=False
        )

    def test_hitlist_passed(self):
        request = self.factory.get(self.url)
        request.user = AnonymousUser()
        get_passed_hitlist()
        response = VoteView.as_view()(request)
        self.assertRedirects(
            response, reverse("core:closed"), fetch_redirect_response=False
        )


class StatusViewTests(TestCase):
    def setUp(self):
        self.url = reverse("core:status")

    def test_status_ok(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertJSONEqual(
            response.content,
            {"status": "ok", "database": "ok"},
        )
        cache_control = response.headers.get("Cache-Control", "")
        self.assertIn("no-cache", cache_control)
        self.assertIn("no-store", cache_control)

    def test_status_head(self):
        response = self.client.head(self.url)
        self.assertEqual(response.status_code, 200)

    @patch(
        "core.views.status.connection.cursor",
        side_effect=OperationalError("db down"),
    )
    def test_status_database_error(self, _mock_cursor):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 503)
        self.assertJSONEqual(
            response.content,
            {"status": "error", "database": "error"},
        )
        self.assertNotIn(b"db down", response.content)


class SimilarTrackViewTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="admin", password="secret"
        )
        self.url = reverse("core:similar-track-list")
        self.artist = Artist.objects.create(name="The Beatles")
        self.track_1 = Track.objects.create(
            title="Let It Be",
            spotify_uri="spotify:track:lib1",
            spotify_url="https://open.spotify.com/track/lib1",
        )
        self.track_1.artists.add(self.artist)
        self.track_2 = Track.objects.create(
            title="Let It Be (Remastered)",
            spotify_uri="spotify:track:lib2",
            spotify_url="https://open.spotify.com/track/lib2",
        )
        self.track_2.artists.add(self.artist)

    def test_requires_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)

    def test_renders_matches_and_prefilled_merge_links(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Dubbele nummers")
        self.assertContains(response, "Let It Be")
        self.assertContains(response, "Remaster / editie")
        self.assertContains(response, f"merge_from={self.track_2.id}")
        self.assertContains(response, f"merge_to={self.track_1.id}")
        self.assertContains(response, "next=")

    def test_respects_threshold_scope_and_invalid_threshold(self):
        self.client.force_login(self.user)
        # threshold=100 excludes remaster pair (score 98)
        response = self.client.get(self.url, {"threshold": "100"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["similar_tracks"]), 0)

        # scope=voted excludes unvoted tracks
        response = self.client.get(self.url, {"scope": "voted"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["similar_tracks"]), 0)

        # invalid threshold falls back to 75
        response = self.client.get(self.url, {"threshold": "not-a-number"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["threshold"], 75)
        self.assertEqual(len(response.context["similar_tracks"]), 1)

        # scope=current with no hitlists falls back to all
        response = self.client.get(self.url, {"scope": "current"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["scope"], "all")

        # scope=voted includes tracks once voted
        hitlist = get_hit_list()
        sub = VoteSubmission.objects.create(
            submitter_name="Voter", hit_list=hitlist
        )
        Vote.objects.create(track=self.track_1, submission=sub, points=5)
        Vote.objects.create(track=self.track_2, submission=sub, points=4)
        response = self.client.get(self.url, {"scope": "voted"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["similar_tracks"]), 1)


class MergeTracksViewTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="admin", password="secret"
        )
        self.url = reverse("core:merge-tracks")
        self.artist = Artist.objects.create(name="Queen")
        self.from_track = Track.objects.create(
            title="Bohemian Rhapsody (Remastered)",
            spotify_uri="spotify:track:old",
            spotify_url="https://open.spotify.com/track/old",
        )
        self.from_track.artists.add(self.artist)
        self.to_track = Track.objects.create(
            title="Bohemian Rhapsody",
            spotify_uri="spotify:track:new",
            spotify_url="https://open.spotify.com/track/new",
        )
        self.to_track.artists.add(self.artist)

        hitlist = get_hit_list()
        sub = VoteSubmission.objects.create(
            submitter_name="Alice", hit_list=hitlist
        )
        Vote.objects.create(track=self.from_track, submission=sub, points=5)

    def test_requires_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)

    def test_prefills_from_query_params_and_renders_preview_and_swap(self):
        self.client.force_login(self.user)
        next_url = "/dashboard/cms/similar-tracks?threshold=80"
        query = urlencode(
            {
                "merge_from": str(self.from_track.id),
                "merge_to": str(self.to_track.id),
                "next": next_url,
            }
        )
        response = self.client.get(f"{self.url}?{query}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["preview_from"], self.from_track)
        self.assertEqual(response.context["preview_to"], self.to_track)
        self.assertEqual(response.context["preview_from_votes"], 1)
        self.assertEqual(response.context["next_url"], next_url)
        self.assertContains(response, "Wissel om")
        self.assertContains(response, "Wordt verwijderd")
        self.assertContains(response, "Blijft behouden")

    def test_invalid_uuid_query_params_handled_gracefully(self):
        self.client.force_login(self.user)
        response = self.client.get(
            f"{self.url}?merge_from=not-a-uuid&merge_to=also-bad"
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["preview_from"])
        self.assertIsNone(response.context["preview_to"])

    def test_post_merges_tracks_flashes_message_and_redirects_to_next(self):
        self.client.force_login(self.user)
        next_url = "/dashboard/cms/similar-tracks?scope=voted"
        response = self.client.post(
            self.url,
            {
                "merge_from": str(self.from_track.id),
                "merge_to": str(self.to_track.id),
                "next": next_url,
            },
            follow=True,
        )
        self.assertRedirects(response, next_url)
        self.assertFalse(Track.objects.filter(id=self.from_track.id).exists())
        self.assertEqual(Vote.objects.filter(track=self.to_track).count(), 1)
        self.assertContains(response, "samengevoegd")
        self.assertContains(response, "1 stemmen verplaatst")

    def test_unsafe_external_next_url_is_ignored(self):
        self.client.force_login(self.user)
        response = self.client.post(
            self.url,
            {
                "merge_from": str(self.from_track.id),
                "merge_to": str(self.to_track.id),
                "next": "https://evil.example/phish",
            },
        )
        self.assertRedirects(
            response,
            reverse("core:similar-track-list"),
            fetch_redirect_response=False,
        )


class DashboardViewTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="admin", password="secret"
        )
        self.url = reverse("core:dashboard")

    def test_requires_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)

    def test_handles_empty_database_without_hitlists(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Nog geen Top 100 lijsten aangemaakt")

    def test_renders_kpis_clickable_tracks_csv_button_and_no_voter_table(self):
        self.client.force_login(self.user)
        hitlist = get_hit_list()
        artist = Artist.objects.create(name="Queen")
        track_top = Track.objects.create(
            title="Bohemian Rhapsody",
            spotify_uri="spotify:track:br1",
            spotify_url="https://open.spotify.com/track/br1",
        )
        track_top.artists.add(artist)
        track_second = Track.objects.create(
            title="Radio Ga Ga",
            spotify_uri="spotify:track:rgg1",
        )
        track_second.artists.add(artist)

        sub = VoteSubmission.objects.create(
            submitter_name="Alice", hit_list=hitlist
        )
        # Insert lower-point vote first to verify ordering by -points
        Vote.objects.create(track=track_second, submission=sub, points=4)
        Vote.objects.create(track=track_top, submission=sub, points=5)

        bad_sub = VoteSubmission.objects.create(
            submitter_name="Invalid Voter",
            hit_list=hitlist,
            is_invalidated=True,
        )
        Vote.objects.create(track=track_second, submission=bad_sub, points=5)

        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["vote_count"], 1)
        self.assertEqual(response.context["invalidated"], 1)
        self.assertEqual(response.context["track_count"], 2)
        self.assertTrue(response.context["is_hitlist_open"])

        # CSV export button present, old voter names table removed
        self.assertContains(
            response, reverse("core:hitlist-export-voters", args=[hitlist.id])
        )
        self.assertNotContains(response, "Stem namen")

        # Clickable track detail links
        self.assertContains(
            response, reverse("core:track-detail", args=[track_top.id])
        )
        self.assertContains(
            response, reverse("core:track-detail", args=[track_second.id])
        )

        # Ordered votes in submission are descending by points (#1 = 5 pt)
        submissions = response.context["submissions"]
        valid_sub = next(s for s in submissions if s.id == sub.id)
        self.assertEqual(
            [v.track.id for v in valid_sub.ordered_votes],
            [track_top.id, track_second.id],
        )

    def test_respects_list_and_tab_query_params(self):
        self.client.force_login(self.user)
        now = datetime.now()
        hitlist_1 = HitList.objects.create(
            name="Old List",
            vote_start_date=now - timedelta(days=20),
            vote_end_date=now - timedelta(days=10),
        )
        hitlist_2 = HitList.objects.create(
            name="New List",
            vote_start_date=now - timedelta(days=1),
            vote_end_date=now + timedelta(days=1),
        )
        response = self.client.get(
            self.url, {"list": str(hitlist_1.id), "tab": "submissions"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["hitlist"], hitlist_1)
        self.assertNotEqual(response.context["hitlist"], hitlist_2)
        self.assertEqual(response.context["active_tab"], "submissions")


class HitListExportVotersViewTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="admin", password="secret"
        )
        self.hitlist = get_hit_list()
        self.url = reverse(
            "core:hitlist-export-voters", args=[self.hitlist.id]
        )

    def test_requires_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)

    def test_exports_csv_and_excludes_invalidated(self):
        self.client.force_login(self.user)
        VoteSubmission.objects.create(
            submitter_name="Valid Voter", hit_list=self.hitlist
        )
        VoteSubmission.objects.create(
            submitter_name="Invalid Voter",
            hit_list=self.hitlist,
            is_invalidated=True,
        )
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        body = response.content.decode("utf-8")
        self.assertIn("Valid Voter", body)
        self.assertNotIn("Invalid Voter", body)

    def test_returns_404_for_unknown_hitlist(self):
        self.client.force_login(self.user)
        response = self.client.get(
            reverse(
                "core:hitlist-export-voters",
                args=["00000000-0000-0000-0000-000000000000"],
            )
        )
        self.assertEqual(response.status_code, 404)


class TrackDetailViewTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="admin", password="secret"
        )
        self.artist = Artist.objects.create(name="AC/DC")
        self.track = Track.objects.create(
            title="Thunderstruck",
            spotify_uri="spotify:track:ts1",
            spotify_url="https://open.spotify.com/track/ts1",
        )
        self.track.artists.add(self.artist)
        self.other = Track.objects.create(
            title="Highway to Hell",
            spotify_uri="spotify:track:hth1",
        )
        self.other.artists.add(self.artist)

        self.ed1 = HitList.objects.create(
            name="Top 100 2025",
            vote_start_date=datetime(2025, 1, 1),
            vote_end_date=datetime(2025, 1, 10),
        )
        self.ed2 = HitList.objects.create(
            name="Top 100 2026",
            vote_start_date=datetime(2026, 1, 1),
            vote_end_date=datetime(2026, 1, 10),
        )

        s1 = VoteSubmission.objects.create(
            submitter_name="Alice", hit_list=self.ed1
        )
        Vote.objects.create(track=self.other, submission=s1, points=5)
        Vote.objects.create(track=self.track, submission=s1, points=3)

        s2 = VoteSubmission.objects.create(
            submitter_name="Bob", hit_list=self.ed2
        )
        Vote.objects.create(track=self.track, submission=s2, points=5)
        Vote.objects.create(track=self.other, submission=s2, points=2)

        s_bad = VoteSubmission.objects.create(
            submitter_name="Charlie",
            hit_list=self.ed2,
            is_invalidated=True,
        )
        Vote.objects.create(track=self.track, submission=s_bad, points=5)

        self.url = reverse("core:track-detail", args=[self.track.id])

    def test_requires_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)

    def test_returns_404_for_unknown_track(self):
        self.client.force_login(self.user)
        response = self.client.get(
            reverse(
                "core:track-detail",
                args=["00000000-0000-0000-0000-000000000000"],
            )
        )
        self.assertEqual(response.status_code, 404)

    def test_renders_points_voters_and_edition_history(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Thunderstruck")
        self.assertContains(response, "AC/DC")
        self.assertContains(response, "Alice")
        self.assertContains(response, "Bob")
        self.assertContains(response, "Charlie")
        self.assertContains(response, "Top 100 2025")
        self.assertContains(response, "Top 100 2026")
        self.assertContains(response, "+1")
        self.assertEqual(response.context["total_points"], 8)
        self.assertEqual(response.context["total_votes"], 2)
        self.assertEqual(response.context["valid_votes_shown"], 2)
        self.assertEqual(response.context["invalid_votes_shown"], 1)
        self.assertEqual(response.context["best_edition"].position, 1)

    def test_filters_voters_by_edition_and_handles_invalid_list_param(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"list": str(self.ed1.id)})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["votes"]), 1)
        self.assertEqual(
            response.context["votes"][0].submission.submitter_name, "Alice"
        )
        self.assertEqual(response.context["points_shown"], 3)

        response = self.client.get(self.url, {"list": "not-a-uuid"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["selected_hitlist_id"], "all")
        self.assertEqual(len(response.context["votes"]), 3)


class ToggleSubmissionInvalidationTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="admin", password="secret"
        )
        self.hitlist = get_hit_list()
        self.submission = VoteSubmission.objects.create(
            submitter_name="Voter", hit_list=self.hitlist
        )
        self.url = reverse(
            "core:toggle-submission-invalidation", args=[self.submission.id]
        )

    def test_toggles_and_redirects_to_safe_next_url(self):
        self.client.force_login(self.user)
        safe_next = "/dashboard/?tab=submissions"
        response = self.client.get(self.url, {"next": safe_next})
        self.assertRedirects(
            response, safe_next, fetch_redirect_response=False
        )
        self.submission.refresh_from_db()
        self.assertTrue(self.submission.is_invalidated)

    def test_ignores_unsafe_external_next_url(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url, {"next": "https://evil.example/phish"}
        )
        self.assertRedirects(
            response, reverse("core:dashboard"), fetch_redirect_response=False
        )
        self.submission.refresh_from_db()
        self.assertTrue(self.submission.is_invalidated)
