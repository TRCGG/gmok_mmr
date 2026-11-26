"""전체 계산 컷오프(C) 규칙.

MMR은 되감기가 없다. 리플은 업로드 후 처음 오는 06:00 KST + 2시간(08:00 KST)까지만
지울 수 있으므로, 전체 계산은 삭제 마감이 지난 경기까지만(``played_date <= C``) 계산한다.
C 이후 경기는 백엔드 배치가 ``--seed=C``로 이어받아 계산한다.

규칙:
    - C는 06:00 KST 정각이다(예: ``2026-12-01T06:00:00+09:00``).
    - 그날 08:00 KST(C + 2시간, 삭제 마감) 이후에 실행한다. 08:10 이후를 권장한다.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta, timezone

import pandas as pd

KST = timezone(timedelta(hours=9), "KST")
CUTOFF_TIME_KST = time(6, 0)
DELETE_GRACE = timedelta(hours=2)
RECOMMENDED_MARGIN = timedelta(minutes=10)


def parse_cutoff(value: str) -> datetime:
    """C 문자열을 읽고 06:00 KST 정각인지 검증한다.

    타임존이 없는 값은 KST인지 UTC인지 모호하므로 거부한다.
    """
    text = (value or "").strip()
    if not text:
        raise ValueError(
            "MMR_CUTOFF is required, e.g. MMR_CUTOFF=2026-12-01T06:00:00+09:00 "
            f"(latest usable: {latest_usable_cutoff().isoformat()})."
        )
    try:
        cutoff = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"MMR_CUTOFF is not an ISO-8601 datetime: {text!r}") from exc
    if cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise ValueError(f"MMR_CUTOFF must include a UTC offset, e.g. +09:00: {text!r}")
    local = cutoff.astimezone(KST)
    if local.timetz().replace(tzinfo=None) != CUTOFF_TIME_KST:
        raise ValueError(f"MMR_CUTOFF must be exactly 06:00 KST: {text!r} is {local.isoformat()}.")
    return local


def delete_deadline(cutoff: datetime) -> datetime:
    """C까지 올라온 경기의 삭제 마감(그날 08:00 KST)."""
    return cutoff + DELETE_GRACE


def assert_cutoff_ready(cutoff: datetime, now: datetime | None = None) -> str | None:
    """삭제 마감이 지났는지 확인한다. 권장 여유(08:10) 전이면 경고 문구를 돌려준다."""
    now = now or datetime.now(UTC)
    deadline = delete_deadline(cutoff)
    if now < deadline:
        raise ValueError(
            f"MMR_CUTOFF={cutoff.isoformat()}: replays up to C can still be deleted until "
            f"{deadline.isoformat()}. Run after {(deadline + RECOMMENDED_MARGIN).isoformat()}."
        )
    if now < deadline + RECOMMENDED_MARGIN:
        return (
            f"WARNING: running within {RECOMMENDED_MARGIN} of the delete deadline "
            f"{deadline.isoformat()}; {(deadline + RECOMMENDED_MARGIN).isoformat()} or later "
            "is recommended."
        )
    return None


def latest_usable_cutoff(now: datetime | None = None) -> datetime:
    """지금 쓸 수 있는 가장 늦은 C(삭제 마감 + 권장 여유가 지난 06:00 KST)."""
    now = (now or datetime.now(UTC)).astimezone(KST)
    candidate = datetime.combine(now.date(), CUTOFF_TIME_KST, KST)
    if now < candidate + DELETE_GRACE + RECOMMENDED_MARGIN:
        candidate -= timedelta(days=1)
    return candidate


def max_played_at_utc(played_at: pd.Series) -> pd.Timestamp | None:
    """``played_at`` 최댓값을 UTC 기준 tz-aware로 돌려준다.

    타임존 없는 값은 UTC 벽시계 시각으로 본다(세션 시간대 UTC 기준).
    """
    values = pd.to_datetime(played_at)
    if values.empty or values.isna().all():
        return None
    latest = values.max()
    return latest.tz_localize(UTC) if latest.tzinfo is None else latest.tz_convert(UTC)


def assert_rows_within_cutoff(played_at: pd.Series, cutoff: datetime) -> pd.Timestamp | None:
    """원천 행이 모두 C 이하인지 확인하고 ``played_at`` 최댓값(UTC)을 돌려준다."""
    latest = max_played_at_utc(played_at)
    if latest is not None and latest > pd.Timestamp(cutoff).tz_convert(UTC):
        raise RuntimeError(
            f"Loaded rows go past MMR_CUTOFF={cutoff.isoformat()}: max played_at={latest.isoformat()}."
        )
    return latest
