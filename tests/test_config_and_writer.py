from __future__ import annotations

import pandas as pd
import pytest
from sqlalchemy.engine import make_url

from harness import config
from harness.db_test import config as db_config
from harness.data_writer import _stamp, save_mmr_results


def test_config_defaults(monkeypatch):
    monkeypatch.delenv("MMR_DATA_SOURCE", raising=False)
    monkeypatch.delenv("MMR_RESULT_SINK", raising=False)
    monkeypatch.delenv("MMR_MATCH_RESULT_TABLE", raising=False)
    monkeypatch.delenv("MMR_SUMMARY_TABLE", raising=False)
    monkeypatch.delenv("MMR_PLAYER_GAME_TABLE", raising=False)
    monkeypatch.delenv("MMR_PLAYER_TABLE", raising=False)

    assert config.get_data_source() == "db"
    assert config.get_result_sink() == "db"
    assert db_config.get_mmr_match_result_table() == "mmr_match_results"
    assert db_config.get_mmr_summary_table() == "mmr_user_summary"
    assert db_config.get_player_game_table() == "player_game"
    assert db_config.get_player_table() == "player"


def test_config_environment_overrides(monkeypatch):
    monkeypatch.setenv("MMR_DATA_SOURCE", "api")
    monkeypatch.setenv("MMR_RESULT_SINK", "api")
    monkeypatch.setenv("MMR_MATCH_RESULT_TABLE", "custom_match")
    monkeypatch.setenv("MMR_SUMMARY_TABLE", "custom_summary")
    monkeypatch.setenv("MMR_PLAYER_GAME_TABLE", "custom_player_game")
    monkeypatch.setenv("MMR_PLAYER_TABLE", "custom_player")

    assert config.get_data_source() == "api"
    assert config.get_result_sink() == "api"
    assert db_config.get_mmr_match_result_table() == "custom_match"
    assert db_config.get_mmr_summary_table() == "custom_summary"
    assert db_config.get_player_game_table() == "custom_player_game"
    assert db_config.get_player_table() == "custom_player"


def test_database_url_overrides_individual_db_settings(monkeypatch):
    database_url = "postgresql+psycopg2://runner:secret@prod.example/league"
    monkeypatch.setenv("DATABASE_URL", database_url)

    url = make_url(db_config.get_db_url())
    assert url.set(query={}) == make_url(database_url)
    assert url.query["options"] == "-c timezone=UTC"


def test_db_url_forces_utc_session_for_individual_settings(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    for name, value in {"DB_USER": "runner", "DB_PASSWORD": "p@ss:word", "DB_HOST": "db",
                        "DB_PORT": "5432", "DB_NAME": "league"}.items():
        monkeypatch.setenv(name, value)

    url = make_url(db_config.get_db_url())
    assert url.password == "p@ss:word"
    assert url.query["options"] == "-c timezone=UTC"


def test_utc_session_option_keeps_other_options_and_explicit_timezone():
    kept = make_url(db_config.with_utc_session(
        "postgresql://u:p@h/d?options=-c%20statement_timeout%3D0&sslmode=require"
    ))
    assert kept.query["options"] == "-c statement_timeout=0 -c timezone=UTC"
    assert kept.query["sslmode"] == "require"

    explicit = "postgresql://u:p@h/d?options=-c%20timezone%3DAsia/Seoul"
    assert db_config.with_utc_session(explicit) == explicit  # 시작 시 SHOW TimeZone이 막는다
    assert db_config.with_utc_session("sqlite:///x.db") == "sqlite:///x.db"


def test_config_rejects_unsafe_table_names(monkeypatch):
    monkeypatch.setenv("MMR_PLAYER_GAME_TABLE", "player_game;drop")

    with pytest.raises(ValueError, match="Unsafe SQL identifier"):
        db_config.get_player_game_table()


def test_writer_stamp_normalizes_columns_before_save():
    out = _stamp(
        pd.DataFrame(
            {
                "TOP_mmr": [1300.123],
                "PLAYER_CODE": ["p1"],
                "player_game_id": [123],
            }
        )
    )

    assert "top_mmr" in out.columns
    assert "player_code" in out.columns
    assert "player_game_id" not in out.columns
    assert out["top_mmr"].item() == 1300.12
    assert "calculated_at" in out.columns


def test_save_mmr_results_rejects_unknown_sink():
    with pytest.raises(ValueError, match="Unsupported MMR_RESULT_SINK"):
        save_mmr_results(pd.DataFrame(), pd.DataFrame(), sink="file")


def test_writer_stamp_rounds_floats_inside_json_columns_like_fixed_columns():
    report = {"TOP": {"dpm": 556.8333333333334, "reference_users": 5, "base_style": "운영형"}}
    out = _stamp(pd.DataFrame({"top_winrate": [45.4321], "position_report": [report]}))

    assert out["top_winrate"].item() == 45.43
    assert out["position_report"].item() == {
        "TOP": {"dpm": 556.83, "reference_users": 5, "base_style": "운영형"}
    }
    # 원본 계산 결과는 반올림하지 않는다.
    assert report["TOP"]["dpm"] == 556.8333333333334


@pytest.mark.parametrize("value, expected", [(0.025, 0.02), (6.905, 6.9), (152.755, 152.76)])
def test_json_floats_use_pandas_rounding_like_fixed_columns(value, expected):
    # Python round(x, 2)는 0.025 → 0.03, 6.905 → 6.91, 152.755 → 152.75로 pandas 방식과 갈린다.
    out = _stamp(pd.DataFrame({
        "fixed": [value],
        "position_report": [{"TOP": {"m": value, "nested": [value]}}],
    }))

    assert out["fixed"].item() == expected
    assert out["position_report"].item() == {"TOP": {"m": expected, "nested": [expected]}}
    assert isinstance(out["position_report"].item()["TOP"]["m"], float)
