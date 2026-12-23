from django import forms

from core.models.music import Track
from core.services.music import TrackService
from core.services.voting import VoteSubmissionService
from core.widgets import TrackSelectWidget


class VoteSubmissionForm(forms.Form):
    name = forms.CharField(max_length=255, min_length=2, required=True)
    song_1 = forms.CharField(max_length=255, min_length=2, required=True)
    song_2 = forms.CharField(max_length=255, min_length=2, required=True)
    song_3 = forms.CharField(max_length=255, min_length=2, required=True)
    song_4 = forms.CharField(max_length=255, min_length=2, required=True)
    song_5 = forms.CharField(max_length=255, min_length=2, required=True)

    def clean(self):
        cleaned_data = super().clean()
        song_1 = cleaned_data.get("song_1")
        song_2 = cleaned_data.get("song_2")
        song_3 = cleaned_data.get("song_3")
        song_4 = cleaned_data.get("song_4")
        song_5 = cleaned_data.get("song_5")
        song_set = {song_1, song_2, song_3, song_4, song_5}
        if len(song_set) != 5:
            raise forms.ValidationError(
                "U kunt niet 2 of meerder keren op hetzelfde nummer stemmen."
            )
        return cleaned_data

    def save(self):
        cleaned_data = super().clean()
        return VoteSubmissionService.create_vote_submission(
            cleaned_data.get("name"),
            cleaned_data.get("song_1"),
            cleaned_data.get("song_2"),
            cleaned_data.get("song_3"),
            cleaned_data.get("song_4"),
            cleaned_data.get("song_5"),
        )


class CustomTrackForm(forms.Form):
    title = forms.CharField(max_length=255, min_length=2, required=True)
    artist = forms.CharField(max_length=255, min_length=2, required=True)

    def save(self):
        cleaned_data = super().clean()
        return TrackService.create_custom_track(
            cleaned_data["title"], cleaned_data["artist"]
        )


class MergeTracksForm(forms.Form):
    merge_from = forms.ModelChoiceField(
        Track.objects.all().order_by("title").prefetch_related("artists"),
        required=True,
        label="Samenvoegen van (wordt verwijderd)",
        widget=TrackSelectWidget(),
    )
    merge_to = forms.ModelChoiceField(
        Track.objects.all().order_by("title").prefetch_related("artists"),
        required=True,
        label="Samenvoegen naar (blijft behouden)",
        widget=TrackSelectWidget(),
    )

    def clean(self):
        cleaned_data = super().clean()
        merge_from = cleaned_data.get("merge_from")
        merge_to = cleaned_data.get("merge_to")
        if merge_from and merge_to and merge_from == merge_to:
            raise forms.ValidationError(
                "Selecteer 2 verschillende nummers om samen te voegen!"
            )
        return cleaned_data

    def save(self) -> tuple[Track, Track, int]:
        from_track: Track = self.cleaned_data["merge_from"]
        to_track: Track = self.cleaned_data["merge_to"]
        moved_votes = TrackService.merge_tracks(from_track.id, to_track.id)
        return from_track, to_track, moved_votes
