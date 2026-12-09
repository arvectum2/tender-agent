"""Read-only integration point for existing daily profiles; never starts DTR."""

from datetime import datetime

from src.modules.daily_tender_run.profiles import load_daily_tender_profile
from src.modules.daily_tender_run.screening import _screen_card
from src.modules.daily_tender_run.soap_discovery.profile_projection import (
    screen_snapshot,
)
from src.modules.daily_tender_run.soap_discovery.soap_catalog import Snapshot


def preview_profiles(
    snapshot: Snapshot, profile_ids: tuple[str, ...], *, now: datetime
):
    if (
        not profile_ids
        or len(profile_ids) > 16
        or len(set(profile_ids)) != len(profile_ids)
    ):
        raise ValueError("profile_scope")
    return tuple(
        screen_snapshot(
            snapshot, load_daily_tender_profile(profile_id), _screen_card, now=now
        )
        for profile_id in profile_ids
    )
