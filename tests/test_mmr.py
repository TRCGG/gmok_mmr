from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from mmr.gold.mmr import (
    DEFAULT_MMR_SETTINGS,
    MMRBaselineStats,
    MMRRuntimeState,
    MMRSettings,
    calculate_k_factor,
    calculate_personal_factor,
    expected_performance,
    make_summary_df_wide,
    update_mmr_elo,
    update_mmr_matches,
    update_single_match_mmr,
    validate_mmr_input_matches,
)


POSITIONS = ("TOP", "JUG", "MID", "ADC", "SUP")


def _valid_mmr_input() -> pd.DataFrame:
    rows = []
    for pos in POSITIONS:
        rows.append(
            {
                "played_at": pd.Timestamp("2026-01-01 10:00:00"),
                "guild_id": "guild-a",
                "replay_code": "g1",
                "player_code": f"{pos.lower()}_winner",
                "position": pos,
                "game_result": 1,
                "game_n_person_contribution": 1.2,
                "game_impact_vs_opponent": 70.0,
            }
        )
        rows.append(
            {
                "played_at": pd.Timestamp("2026-01-01 10:00:00"),
                "guild_id": "guild-a",
                "replay_code": "g1",
                "player_code": f"{pos.lower()}_loser",
                "position": pos,
                "game_result": 0,
                "game_n_person_contribution": 0.8,
                "game_impact_vs_opponent": 30.0,
            }
        )
    return pd.DataFrame(rows)


def test_expected_performance_is_even_for_equal_mmr():
    assert expected_performance(1300, 1300) == 0.5


def test_calculate_k_factor_decays_but_has_floor():
    assert calculate_k_factor(1300) == 1.0
    assert calculate_k_factor(1600) < 1.0
    assert calculate_k_factor(9999) == 0.35


def test_calculate_k_factor_accepts_custom_settings():
    settings = MMRSettings(k_decay_start=1000, k_decay_rate=0.01, k_min=0.2)

    assert calculate_k_factor(1100, settings=settings) == 0.2


def test_calculate_personal_factor_prefers_position_baseline():
    row = pd.Series({
        "position": "SUP",
        "game_n_person_contribution": 1.2,
        "game_impact_vs_opponent": 55.0,
    })

    overall_based = calculate_personal_factor(row, f1_mean=1.0, f2_mean=50.0)
    position_based = calculate_personal_factor(
        row,
        f1_mean=1.0,
        f2_mean=50.0,
        f1_position_mean={"SUP": 1.2},
        f2_position_mean={"SUP": 55.0},
    )

    assert position_based == pytest.approx(1.0)
    assert overall_based > position_based


def test_validate_mmr_input_matches_accepts_valid_ten_player_match():
    validate_mmr_input_matches(_valid_mmr_input())


def test_validate_mmr_input_matches_rejects_incomplete_match():
    df = _valid_mmr_input().iloc[:-1].copy()

    with pytest.raises(ValueError, match="each replay_code must contain 10 rows"):
        validate_mmr_input_matches(df)


def test_validate_mmr_input_matches_rejects_position_without_winner_and_loser():
    df = _valid_mmr_input()
    df.loc[df["player_code"] == "top_loser", "game_result"] = 1

    with pytest.raises(ValueError, match="one winner and one loser"):
        validate_mmr_input_matches(df)


def test_update_mmr_elo_creates_expected_columns_and_direction():
    updated, summary = update_mmr_elo(_valid_mmr_input())

    assert {"mmr_change", "pos_cumulative_mmr", "total_mmr"}.issubset(updated.columns)
    assert updated.loc[updated["player_code"] == "top_winner", "mmr_change"].item() > 0
    assert updated.loc[updated["player_code"] == "top_loser", "mmr_change"].item() < 0
    assert {"top_winner", "top_loser"}.issubset(set(summary["player_code"]))


def test_update_mmr_elo_accepts_custom_settings():
    settings = MMRSettings(
        initial_mmr=DEFAULT_MMR_SETTINGS.initial_mmr + 100,
        positions=POSITIONS,
    )

    updated, _ = update_mmr_elo(_valid_mmr_input(), settings=settings)

    assert updated["pre_game_pos_mmr"].eq(settings.initial_mmr).all()


def test_update_mmr_matches_matches_update_mmr_elo_rows():
    df = _valid_mmr_input()

    updated_from_core = update_mmr_matches(df)
    updated_from_public, _ = update_mmr_elo(df)

    pd.testing.assert_frame_equal(
        updated_from_core.reset_index(drop=True),
        updated_from_public.reset_index(drop=True),
    )


def test_update_single_match_mmr_uses_runtime_state_and_baseline():
    df = _valid_mmr_input()
    state = MMRRuntimeState()
    baseline = MMRBaselineStats.from_df(df)

    single_updated = update_single_match_mmr(df, state=state, baseline=baseline)
    full_updated, _ = update_mmr_elo(df)

    pd.testing.assert_frame_equal(
        single_updated.reset_index(drop=True),
        full_updated.reset_index(drop=True),
    )
    assert state.player_pos_record[("guild-a", "top_winner")]["TOP"]["total"] == 1
    assert state.player_pos_mmr[("guild-a", "top_winner")]["TOP"] == single_updated.loc[
        single_updated["player_code"] == "top_winner",
        "pos_cumulative_mmr",
    ].item()


def test_make_summary_df_wide_contains_position_columns():
    updated, _ = update_mmr_elo(_valid_mmr_input())
    summary = make_summary_df_wide(updated)

    assert "TOP_mmr" in summary.columns
    assert "TOP_winrate" in summary.columns
    assert "TOP_games" in summary.columns
    assert np.isclose(summary.loc[summary["player_code"] == "top_winner", "overall_winrate"].item(), 100)


def test_summary_games_is_zero_for_positions_without_games():
    # 계약: 그 포지션 경기가 없으면 {pos}_mmr·{pos}_winrate는 NULL, {pos}_games는 0.
    summary = make_summary_df_wide(update_mmr_elo(_valid_mmr_input())[0])

    row = summary[summary["player_code"].eq("top_winner")].iloc[0]
    assert row["TOP_games"] == 1
    for pos in ("JUG", "MID", "ADC", "SUP"):
        assert row[f"{pos}_games"] == 0
        assert pd.isna(row[f"{pos}_mmr"])
        assert pd.isna(row[f"{pos}_winrate"])
    for pos in POSITIONS:
        assert summary[f"{pos}_games"].notna().all()
        assert pd.api.types.is_integer_dtype(summary[f"{pos}_games"])


def test_same_player_starts_at_initial_mmr_in_another_guild():
    first = _valid_mmr_input()
    second = first.copy()
    second["guild_id"] = "guild-b"
    second["replay_code"] = "g1"  # Replay codes may repeat in different guilds.
    second["played_at"] = pd.Timestamp("2026-01-02 10:00:00")

    updated, summary = update_mmr_elo(pd.concat([first, second], ignore_index=True))
    top_winner = updated[updated["player_code"] == "top_winner"]

    assert top_winner["pre_game_pos_mmr"].tolist() == [1300, 1300]
    assert set(summary.loc[summary["player_code"] == "top_winner", "guild_id"]) == {
        "guild-a", "guild-b"
    }
    assert summary.loc[summary["player_code"] == "top_winner", "total_games"].tolist() == [1, 1]


def test_full_service_returns_separate_guild_summaries(monkeypatch):
    from mmr.serving import service

    first = _valid_mmr_input()
    second = first.copy()
    second["guild_id"] = "guild-b"
    second["played_at"] = pd.Timestamp("2026-01-02 10:00:00")
    feature_df = pd.concat([first, second], ignore_index=True)
    monkeypatch.setattr(service, "build_feature_dataframe", lambda raw, baseline: feature_df)
    monkeypatch.setattr(service, "_game_impact_baseline_from_payload", lambda payload: None)

    result = service.calculate_full_mmr({
        "matches": [{"placeholder": True}],
        "mmr_baseline": {"f1_mean": 1.0, "f2_mean": 50.0},
        "game_impact_baseline": {"placeholder": True},
    })

    rows = [row for row in result["user_summary"] if row["player_code"] == "top_winner"]
    assert {row["guild_id"] for row in rows} == {"guild-a", "guild-b"}
    assert all(row["total_games"] == 1 for row in rows)
    assert result["metadata"]["match_count"] == 2


def test_incremental_state_keeps_same_player_separate_by_guild():
    from mmr.serving.service import _runtime_state_from_payload

    state = _runtime_state_from_payload([
        {"guild_id": "guild-a", "player_code": "alice", "position": "TOP", "pos_mmr": 1700},
        {"guild_id": "guild-b", "player_code": "alice", "position": "TOP", "pos_mmr": 1300},
    ])

    assert state.get_pos_mmr(("guild-a", "alice"), "TOP") == 1700
    assert state.get_pos_mmr(("guild-b", "alice"), "TOP") == 1300


# ---------------------------------------------------------------------------
# 정수 반올림: .5에서 0에서 먼 쪽 (백엔드·Postgres numeric ROUND와 동일)
# ---------------------------------------------------------------------------

def test_round_half_away_from_zero_ties():
    from fractions import Fraction

    from mmr.gold.mmr import round_half_away_from_zero

    assert round_half_away_from_zero(-12.5) == -13  # Python round()는 -12
    assert round_half_away_from_zero(-22.5) == -23  # Python round()는 -22
    assert round_half_away_from_zero(12.5) == 13  # Python round()는 12
    assert round_half_away_from_zero(Fraction(2613, 2)) == 1307  # 1306.5
    assert round_half_away_from_zero(-12.4) == -12
    assert round_half_away_from_zero(-12.6) == -13
    assert round_half_away_from_zero(12.499999999999998) == 12


def test_total_mmr_weighted_average_tie_rounds_away_from_zero():
    from mmr.gold.mmr import MMRRuntimeState

    state = MMRRuntimeState()
    player = ("g", "p")
    state.player_pos_mmr[player] = {"TOP": 1312, "MID": 1301}
    state.player_pos_record[player] = {
        "TOP": {"win": 1, "total": 1},
        "MID": {"win": 0, "total": 1},
    }

    # (1312 + 1301) / 2 = 1306.5 → 1307 (Python round()는 1306)
    assert state.calculate_total_mmr(player) == 1307


def test_negative_delta_tie_rounds_away_from_zero():
    # 패자 f1 = 1.9655560456566725이면 f1 ** 0.6 == 1.5 (float 정확값)이고,
    # f2 = 1, 기대 승률 0.5(같은 MMR), k = 1이라 delta = -15 * 1.5 = -22.5(정확한 동률)이다.
    # 짝수 쪽 반올림이면 -22, 0에서 먼 쪽이면 -23.
    from mmr.gold.mmr import MMRBaselineStats, MMRRuntimeState, update_single_match_mmr

    loser_f1 = 1.9655560456566725
    assert loser_f1 ** 0.6 == 1.5
    positions = ("TOP", "JUG", "MID", "ADC", "SUP")
    rows = []
    for position in positions:
        for result in (1, 0):
            rows.append({
                "played_at": pd.Timestamp("2026-01-01"),
                "replay_code": "tie",
                "guild_id": "g",
                "player_code": f"{position}-{result}",
                "position": position,
                "game_result": result,
                "game_impact_vs_opponent": 50.0,
                "game_n_person_contribution": 1.0 if result else loser_f1,
            })
    baseline = MMRBaselineStats(
        f1_mean=1.0,
        f2_mean=50.0,
        f1_position_mean={pos: 1.0 for pos in positions},
        f2_position_mean={pos: 50.0 for pos in positions},
    )

    out = update_single_match_mmr(pd.DataFrame(rows), state=MMRRuntimeState(), baseline=baseline)

    losers = out[out["game_result"].eq(0)]
    assert losers["final_factor"].eq(1.5).all()
    assert losers["mmr_change"].eq(-23).all()  # Python round(-22.5)는 -22
    assert out[out["game_result"].eq(1)]["mmr_change"].eq(20).all()


# ---------------------------------------------------------------------------
# factor 반올림: 계산 단계에서는 반올림하지 않고, 저장 시 둘째 자리 1회만
# ---------------------------------------------------------------------------

def test_factors_are_not_rounded_and_stored_with_single_rounding():
    # actual = 0.134951이면 넷째 자리 반올림을 먼저 하면 0.135 → 저장 시 0.14가 되고,
    # 한 번만 반올림하면 0.13이다(백엔드와 동일해야 하는 값).
    from harness.data_writer import _stamp

    positions = ("TOP", "JUG", "MID", "ADC", "SUP")
    rows = []
    for position in positions:
        for result in (1, 0):
            impact = 50.0
            if position == "TOP":
                impact = 13.4951 if result else 86.5049
            rows.append({
                "played_at": pd.Timestamp("2026-01-01"),
                "replay_code": "r",
                "guild_id": "g",
                "player_code": f"{position}-{result}",
                "position": position,
                "game_result": result,
                "game_impact_vs_opponent": impact,
                "game_n_person_contribution": 1.0,
            })
    baseline = MMRBaselineStats(
        f1_mean=1.0,
        f2_mean=50.0,
        f1_position_mean={pos: 1.0 for pos in positions},
        f2_position_mean={pos: 50.0 for pos in positions},
    )
    df = pd.DataFrame(rows)

    out = update_single_match_mmr(df, state=MMRRuntimeState(), baseline=baseline)
    top_winner = out[out["player_code"].eq("TOP-1")].iloc[0]
    source = df[df["player_code"].eq("TOP-1")].iloc[0]

    expected = expected_performance(1300, 1300)
    actual = 13.4951 / 100
    relative_factor = actual / expected
    personal_factor = calculate_personal_factor(
        source,
        1.0,
        50.0,
        f1_position_mean=baseline.f1_position_mean,
        f2_position_mean=baseline.f2_position_mean,
    )
    final_factor = personal_factor * (relative_factor ** DEFAULT_MMR_SETTINGS.gamma)
    raw = {
        "expected_score": expected,
        "actual_score": actual,
        "relative_factor": relative_factor,
        "personal_factor": personal_factor,
        "final_factor": final_factor,
    }
    for column, value in raw.items():
        assert top_winner[column] == value, column

    stored = _stamp(out.reset_index(drop=True))
    stored_top = stored[stored["player_code"].eq("TOP-1")].iloc[0]
    for column, value in raw.items():
        assert stored_top[column] == pd.Series([value]).round(2).item(), column
    assert stored_top["actual_score"] == 0.13  # 이중 반올림이면 0.14
