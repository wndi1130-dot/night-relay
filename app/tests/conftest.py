# rust-exception: existing 예선 FastAPI·SQLite·SciPy 설계와 현장 Python 환경을 유지한다.
import time
from dataclasses import dataclass
import pytest
from app.db import Database


@dataclass
class FakeClock:
    value: int = 1797596400
    def __call__(self):
        return self.value
    def advance(self, seconds):
        self.value += seconds


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def database(tmp_path,clock):
    database=Database(tmp_path/"공백이 있는 성수"/"릴레이 시험.db")
    database.initialize(clock())
    return database
