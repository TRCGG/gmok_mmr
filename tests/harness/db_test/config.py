"""DB 테스트용 환경변수 설정 모듈.

백엔드 API 완성 후 db_test 패키지 전체와 함께 삭제한다.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from sqlalchemy.engine import URL, make_url

try:
    from dotenv import load_dotenv

    _PROJECT_ROOT = Path(__file__).resolve().parents[3]
    load_dotenv(_PROJECT_ROOT / ".env")
except ImportError:
    pass


UTC_SESSION_OPTION = "-c timezone=UTC"


def get_db_url() -> str:
    """환경변수로 SQLAlchemy PostgreSQL 접속 URL을 만든다.

    PostgreSQL 접속은 세션 시간대를 UTC로 고정한다(``options=-c timezone=UTC``).
    ``played_at``은 타임존 없는 컬럼이고 백엔드는 UTC 벽시계 시각으로 읽고 쓴다.
    세션이 Asia/Seoul이면 tz-aware 값이 9시간 밀려 저장된다.
    """
    database_url = os.environ.get("DATABASE_URL")
    if database_url:
        return with_utc_session(database_url)

    url = URL.create(
        "postgresql+psycopg2",
        username=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        host=os.environ.get("DB_HOST", "localhost"),
        port=int(os.environ.get("DB_PORT", "5432")),
        database=os.environ["DB_NAME"],
    )
    return with_utc_session(url.render_as_string(hide_password=False))


def with_utc_session(database_url: str) -> str:
    """PostgreSQL URL이면 세션 시간대를 UTC로 지정하는 접속 옵션을 붙인다.

    이미 ``timezone``을 지정한 URL은 그대로 둔다. 실제 세션 값은 1회 계산 시작 시
    ``SHOW TimeZone``으로 다시 확인한다.
    """
    url = make_url(database_url)
    if url.get_backend_name() != "postgresql":
        return database_url
    options = url.query.get("options", "")
    if isinstance(options, tuple):
        options = " ".join(options)
    if "timezone" in options.lower():
        return database_url
    merged = f"{options} {UTC_SESSION_OPTION}".strip()
    return url.update_query_dict({"options": merged}).render_as_string(hide_password=False)


def get_player_game_table() -> str:
    """DB loader가 조회할 원천 player-game 테이블명을 반환한다."""
    return _safe_sql_identifier(os.environ.get("MMR_PLAYER_GAME_TABLE", "player_game"))


def get_player_table() -> str:
    """DB loader가 조회할 원천 player 테이블명을 반환한다."""
    return _safe_sql_identifier(os.environ.get("MMR_PLAYER_TABLE", "player"))


def get_mmr_match_result_table() -> str:
    """row 단위 MMR 결과를 저장할 DB 테이블명을 반환한다."""
    return os.environ.get("MMR_MATCH_RESULT_TABLE", "mmr_match_results")


def get_mmr_summary_table() -> str:
    """플레이어 단위 MMR 요약 결과를 저장할 DB 테이블명을 반환한다."""
    return os.environ.get("MMR_SUMMARY_TABLE", "mmr_user_summary")


def get_mmr_baseline_table() -> str:
    """DB 테스트용 baseline 테이블명을 반환한다."""
    return _safe_sql_identifier(os.environ.get("MMR_BASELINE_TABLE", "mmr_baselines"))


def _safe_sql_identifier(value: str) -> str:
    """SQL 문자열 보간 전에 단순 테이블 식별자 형식인지 검증한다."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise ValueError(f"Unsafe SQL identifier: {value!r}")
    return value
