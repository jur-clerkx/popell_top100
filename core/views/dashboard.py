import logging
import uuid
from typing import Any, Optional

from django.contrib import messages
from django.db.models import Count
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
from core.models.voting import HitList, VoteSubmission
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


logger = logging.getLogger(__name__)


class DashboardView(LoginRequiredMixin, TemplateView):
    template_name = "dashboard/index.html"

    def get(self, request, *args, **kwargs):
        if "list" in request.GET:
            hitlist = get_object_or_404(HitList, id=request.GET["list"])
            SettingsService.set_current_hitlist(request, hitlist)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["hitlists"] = HitList.objects.all()
        ctx["hitlist"] = SettingsService.get_current_hitlist(self.request)
        ctx["vote_count"] = VoteSubmission.objects.filter(
            hit_list=ctx["hitlist"], is_invalidated=False
        ).count()
        ctx["invalidated"] = VoteSubmission.objects.filter(
            hit_list=ctx["hitlist"], is_invalidated=True
        ).count()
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

    def _get_safe_next_url(self) -> Optional[str]:
        candidate = self.request.POST.get("next") or self.request.GET.get(
            "next"
        )
        if not candidate:
            return None
        if url_has_allowed_host_and_scheme(
            url=candidate,
            allowed_hosts={self.request.get_host()},
            require_https=self.request.is_secure(),
        ):
            return candidate
        return None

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
        ctx["next_url"] = self._get_safe_next_url()
        return ctx

    def get_success_url(self) -> str:
        return self._get_safe_next_url() or str(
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
        submission = VoteSubmission.objects.get(id=votesubmissionid)
        submission.is_invalidated = not submission.is_invalidated
        submission.save()
        return redirect(reverse_lazy(DASHBOARD_URL))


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
