# rust-exception: existing 예선 FastAPI·SQLite·SciPy 설계와 현장 Python 환경을 유지한다.
class RuleError(Exception):
    def __init__(self, status, http=409, **info):
        self.status = status
        self.http = http
        self.info = info
        super().__init__(status)


def require(condition, status, http=409, **info):
    if not condition:
        raise RuleError(status, http, **info)
