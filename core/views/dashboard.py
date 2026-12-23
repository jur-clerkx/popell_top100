import datetime
import logging
import uuid
from typing import Any, Optional

from django.contrib import messages
from django.db.models import Count, Prefetch
from django.http import HttpRequest
from django.shortcuts import get_object_or_404, redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import (
    TemplateView,
    ListView,
    CreateView,
    UpdateView,
    FormView,
    DeleteView,
)
from django.urls import reverse_lazy
from django.contrib.auth.mixins import LoginRequiredMixin

from core.forms import MergeTracksForm
from core.models.music import Track
from core.models.voting import HitList, Vote, VoteSubmission
from core.services.music import SimilarTrackService
from core.services.settings import SettingsService
from core.services.voting import HitListService
from core.spotify import spotify
from core.widgets import CustomDateTimeInput
from tinymce.widgets import TinyMCE  # type: ignore

HITLIST_LIST_URL = "core:hitlist-list"
DASHBOARD_URL = "core:dashboard"
SIMILAR_TRACK_LIST_URL = "core:similar-track-list"
THRESHOLD_CHOICES = [65, 70, 75, 80, 85, 90]
VALID_SCOPES = {"all", "voted", "current"}
VALID_DASHBOARD_TABS = {"standings", "submissions"}


logger = logging.getLogger(__name__)


def _get_safe_next_url(request: HttpRequest) -> Optional[str]:
    candidate = request.POST.get("next") or request.GET.get("next")
    if not candidate:
        return None
    if url_has_allowed_host_and_scheme(
        url=candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return None


class DashboardView(LoginRequiredMixin, TemplateView):
    template_name = "dashboard/index.html"

    def get(self, request, *args, **kwargs):
        if "list" in request.GET:
            hitlist = get_object_or_404(HitList, id=request.GET["list"])
            SettingsService.set_current_hitlist(request, hitlist)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(**kwargs)
        hitlists = HitList.objects.all().order_by("-vote_start_date", "name")
        try:
            hitlist = SettingsService.get_current_hitlist(self.request)
        except HitList.DoesNotExist:
            hitlist = HitList.objects.order_by("-vote_start_date").first()
            SettingsService.set_current_hitlist(self.request, hitlist)

        active_tab = self.request.GET.get("tab", "standings")
        if active_tab not in VALID_DASHBOARD_TABS:
            active_tab = "standings"

        if hitlist is not None:
            standings = list(hitlist.get_list())
            ordered_votes_qs = (
                Vote.objects.select_related("track")
                .prefetch_related("track__artists")
                .order_by("-points")
            )
            submissions = list(
                VoteSubmission.objects.filter(hit_list=hitlist)
                .order_by("-timestamp")
                .prefetch_related(
                    Prefetch(
                        "vote_set",
                        queryset=ordered_votes_qs,
                        to_attr="ordered_votes",
                    )
                )
            )
            vote_count = sum(1 for s in submissions if not s.is_invalidated)
            invalidated = len(submissions) - vote_count
            track_count = len(standings)
            now = datetime.datetime.now()
            is_hitlist_open = (
                not hitlist.is_closed
                and hitlist.vote_start_date <= now <= hitlist.vote_end_date
            )
        else:
            standings = []
            submissions = []
            vote_count = 0
            invalidated = 0
            track_count = 0
            is_hitlist_open = False

        ctx["hitlists"] = hitlists
        ctx["hitlist"] = hitlist
        ctx["standings"] = standings
        ctx["submissions"] = submissions
        ctx["vote_count"] = vote_count
        ctx["invalidated"] = invalidated
        ctx["track_count"] = track_count
        ctx["is_hitlist_open"] = is_hitlist_open
        ctx["active_tab"] = active_tab
        return ctx


class TrackDetailView(LoginRequiredMixin, TemplateView):
    template_name = "dashboard/track_detail.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(**kwargs)
        track = get_object_or_404(
            Track.objects.prefetch_related("artists"), id=kwargs["pk"]
        )
        edition_history = HitListService.get_track_edition_history(track)

        try:
            current_hitlist = SettingsService.get_current_hitlist(self.request)
        except HitList.DoesNotExist:
            current_hitlist = None

        current_edition_stats = None
        if current_hitlist is not None:
            current_edition_stats = next(
                (
                    e
                    for e in edition_history
                    if e.hitlist.id == current_hitlist.id
                ),
                None,
            )
        if current_edition_stats is None and edition_history:
            current_edition_stats = edition_history[0]

        total_points = sum(e.points for e in edition_history)
        total_votes = sum(e.vote_count for e in edition_history)
        ranked_editions = [
            e for e in edition_history if e.position is not None
        ]
        best_edition = (
            min(ranked_editions, key=lambda e: e.position or 0)
            if ranked_editions
            else None
        )

        selected_list_param = self.request.GET.get("list", "all")
        selected_hitlist_id = "all"
        votes_qs = (
            Vote.objects.filter(track=track)
            .select_related("submission", "submission__hit_list")
            .order_by(
                "-submission__hit_list__vote_start_date",
                "-points",
                "-submission__timestamp",
            )
        )
        if selected_list_param != "all":
            try:
                parsed_uuid = uuid.UUID(selected_list_param)
            except (ValueError, TypeError):
                parsed_uuid = None
            if (
                parsed_uuid is not None
                and HitList.objects.filter(id=parsed_uuid).exists()
            ):
                votes_qs = votes_qs.filter(submission__hit_list_id=parsed_uuid)
                selected_hitlist_id = str(parsed_uuid)

        votes = list(votes_qs)
        valid_votes_shown = sum(
            1 for v in votes if not v.submission.is_invalidated
        )
        invalid_votes_shown = len(votes) - valid_votes_shown
        points_shown = sum(
            v.points for v in votes if not v.submission.is_invalidated
        )

        ctx["track"] = track
        ctx["edition_history"] = edition_history
        ctx["current_hitlist"] = current_hitlist
        ctx["current_edition_stats"] = current_edition_stats
        ctx["total_points"] = total_points
        ctx["total_votes"] = total_votes
        ctx["best_edition"] = best_edition
        ctx["editions_ranked_count"] = len(ranked_editions)
        ctx["editions_total_count"] = len(edition_history)
        ctx["votes"] = votes
        ctx["selected_hitlist_id"] = selected_hitlist_id
        ctx["valid_votes_shown"] = valid_votes_shown
        ctx["invalid_votes_shown"] = invalid_votes_shown
        ctx["points_shown"] = points_shown
        ctx["return_url"] = self.request.get_full_path()
        return ctx


class HistListListView(LoginRequiredMixin, ListView):
    model = HitList
    template_name = "dashboard/cms/hitlistlist.html"


class SimilarTrackView(LoginRequiredMixin, TemplateView):
    template_name = "dashboard/cms/similartracks.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(**kwargs)
        raw_threshold = self.request.GET.get("threshold", "75")
        try:
            threshold = int(raw_threshold)
        except (ValueError, TypeError):
            threshold = 75
        threshold = max(50, min(100, threshold))

        scope = self.request.GET.get("scope", "all")
        if scope not in VALID_SCOPES:
            scope = "all"

        try:
            current_hitlist = SettingsService.get_current_hitlist(self.request)
        except HitList.DoesNotExist:
            current_hitlist = None

        if scope == "current" and current_hitlist is None:
            scope = "all"

        ctx["similar_tracks"] = SimilarTrackService.get_similar_tracks(
            threshold=threshold,
            scope=scope,
            hitlist=current_hitlist,
        )
        ctx["threshold"] = threshold
        ctx["threshold_choices"] = THRESHOLD_CHOICES
        ctx["scope"] = scope
        ctx["current_hitlist"] = current_hitlist
        ctx["return_url"] = self.request.get_full_path()
        return ctx


class HitListCreateView(LoginRequiredMixin, CreateView):
    model = HitList
    template_name = "dashboard/cms/hitlistcreate.html"
    fields = [
        "name",
        "vote_start_date",
        "vote_end_date",
        "description",
        "theme",
    ]
    success_url = reverse_lazy(HITLIST_LIST_URL)

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        form.fields["vote_start_date"].widget = CustomDateTimeInput()
        form.fields["vote_end_date"].widget = CustomDateTimeInput()
        form.fields["description"].widget = TinyMCE()
        return form


class HitListUpdateView(LoginRequiredMixin, UpdateView):
    model = HitList
    template_name = "dashboard/cms/hitlistupdate.html"
    fields = [
        "name",
        "vote_start_date",
        "vote_end_date",
        "description",
        "theme",
        "is_closed",
    ]
    success_url = reverse_lazy(HITLIST_LIST_URL)

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        form.fields["vote_start_date"].widget = CustomDateTimeInput()
        form.fields["vote_end_date"].widget = CustomDateTimeInput()
        form.fields["description"].widget = TinyMCE()
        return form


class HitListDeleteView(LoginRequiredMixin, DeleteView):
    model = HitList
    success_url = reverse_lazy(HITLIST_LIST_URL)
    template_name = "dashboard/cms/hitlistdelete.html"


class HitListExportView(LoginRequiredMixin, View):
    def get(self, request, pk, *args, **kwargs):
        hitlist = get_object_or_404(HitList, id=pk)
        return HitListService.export_to_excel(hitlist)


class HitListExportVotersView(LoginRequiredMixin, View):
    def get(self, request, pk, *args, **kwargs):
        hitlist = get_object_or_404(HitList, id=pk)
        return HitListService.export_voters_to_csv(hitlist)


class CustomTrackListView(LoginRequiredMixin, ListView):
    model = Track
    template_name = "dashboard/cms/tracklist.html"

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .prefetch_related("artists")
            .filter(is_non_spotify=True)
        )


class CustomTrackUpdateView(LoginRequiredMixin, UpdateView):
    model = Track
    template_name = "dashboard/cms/trackupdate.html"
    fields = ["title", "artists", "preview_url", "image_url"]
    success_url = reverse_lazy("core:custom-track-list")

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        form.fields["artists"].queryset = form.fields[
            "artists"
        ].queryset.filter(is_non_spotify=True)
        return form


class MergeTracksView(LoginRequiredMixin, FormView):
    form_class = MergeTracksForm
    template_name = "dashboard/cms/mergetracks.html"

    def _parse_track_from_param(self, param_name: str) -> Optional[Track]:
        raw = self.request.GET.get(param_name)
        if not raw:
            return None
        try:
            parsed_uuid = uuid.UUID(raw)
        except (ValueError, TypeError):
            return None
        return (
            Track.objects.prefetch_related("artists")
            .annotate(vote_count=Count("vote", distinct=True))
            .filter(id=parsed_uuid)
            .first()
        )

    def get_initial(self) -> dict[str, Any]:
        initial = super().get_initial()
        merge_from = self._parse_track_from_param("merge_from")
        merge_to = self._parse_track_from_param("merge_to")
        if merge_from is not None:
            initial["merge_from"] = merge_from
        if merge_to is not None:
            initial["merge_to"] = merge_to
        return initial

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(**kwargs)
        preview_from = self._parse_track_from_param("merge_from")
        preview_to = self._parse_track_from_param("merge_to")
        ctx["preview_from"] = preview_from
        ctx["preview_to"] = preview_to
        ctx["preview_from_votes"] = (
            int(getattr(preview_from, "vote_count", 0))
            if preview_from is not None
            else 0
        )
        ctx["preview_to_votes"] = (
            int(getattr(preview_to, "vote_count", 0))
            if preview_to is not None
            else 0
        )
        ctx["next_url"] = _get_safe_next_url(self.request)
        return ctx

    def get_success_url(self) -> str:
        return _get_safe_next_url(self.request) or str(
            reverse_lazy(SIMILAR_TRACK_LIST_URL)
        )

    def form_valid(self, form: MergeTracksForm):
        from_track, to_track, moved_votes = form.save()
        messages.success(
            self.request,
            f'"{from_track}" is samengevoegd met "{to_track}" '
            f"({moved_votes} stemmen verplaatst).",
        )
        return super().form_valid(form)


class ToggleSubmissionInvalidation(LoginRequiredMixin, View):
    def get(self, request, votesubmissionid, *args, **kwargs):
        submission = get_object_or_404(VoteSubmission, id=votesubmissionid)
        submission.is_invalidated = not submission.is_invalidated
        submission.save()
        return redirect(
            _get_safe_next_url(request) or reverse_lazy(DASHBOARD_URL)
        )


class HitListCreateSpotifyPlaylistView(View):
    def get(self, request, hitlist_id, *args, **kwargs):
        hitlist = get_object_or_404(HitList, id=hitlist_id)
        try:
            HitListService.create_spotify_list(
                hitlist, request.session.get("spotify_token")
            )
        except Exception as e:
            logger.error("Failed to create spotify playlist!")
            logger.error(e)
            request.session["spotify_token"] = None
        return redirect(reverse_lazy(DASHBOARD_URL))


class SpotifyOAuthView(View):
    def get(self, request):
        spotify_oauth = spotify.get_spotify_oauth()
        callback_code = request.GET.get("code", None)
        if callback_code:
            # Found callback code, add access token to session
            access_token = spotify_oauth.get_access_token(callback_code)[
                "access_token"
            ]
            request.session["spotify_token"] = access_token
            return redirect(reverse_lazy(DASHBOARD_URL))
        else:
            return redirect(spotify_oauth.get_authorize_url())
