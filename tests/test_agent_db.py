"""Permission boundary tests: what the agent's connection can and cannot do."""
import duckdb
import pytest

from agents.agent_db import connect_readonly


@pytest.fixture
def snap(tmp_path):
    src = duckdb.connect()
    for t in ["ticks", "inav", "alerts"]:
        src.execute(f"copy (select 1 as x) to '{(tmp_path / f'{t}.parquet').as_posix()}' (format parquet)")
    (tmp_path / "secret.csv").write_text("answer\nsplit\n")
    return tmp_path


def test_allowed_tables_are_readable(snap):
    con = connect_readonly(snap)
    assert con.execute("select count(*) from alerts").fetchone()[0] == 1


def test_client_blocks_does_not_exist(snap):
    with pytest.raises(duckdb.CatalogException):
        connect_readonly(snap).sql("select * from client_blocks")


def test_cannot_read_other_files(snap):
    with pytest.raises(duckdb.Error):
        connect_readonly(snap).sql(f"select * from read_csv('{(snap / 'secret.csv').as_posix()}')")


def test_cannot_attach_live_db(snap, tmp_path):
    with pytest.raises(duckdb.Error):
        connect_readonly(snap).execute(f"attach '{(tmp_path / 'live.duckdb').as_posix()}'")


def test_cannot_turn_file_access_back_on(snap):
    with pytest.raises(duckdb.Error):
        connect_readonly(snap).execute("set enable_external_access = true")
