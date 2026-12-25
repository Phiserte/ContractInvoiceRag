"""Every test writes to a throwaway copy of the database, never to db/app.sqlite."""
import shutil

import pytest

from contract_checker import database


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    copy = tmp_path / "app.sqlite"
    shutil.copy(database.DB, copy)
    for function in (database.query, database.write):
        monkeypatch.setattr(function, "__defaults__", function.__defaults__[:-1] + (copy,))
    return copy
