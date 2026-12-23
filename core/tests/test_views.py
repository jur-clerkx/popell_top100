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
