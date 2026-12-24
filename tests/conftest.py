import pytest

from zsbt import importer, sample


@pytest.fixture(scope="session")
def packs(tmp_path_factory):
    return sample.all_packs(tmp_path_factory.mktemp("packs"))


@pytest.fixture(scope="session")
def con(tmp_path_factory, packs):
    """只读用的共享数据库；要改数据的测试自己另建。"""
    c = importer.connect(tmp_path_factory.mktemp("db") / "db.duckdb")
    for p in packs:
        rep = importer.import_zip(c, p)
        assert not rep.error
    yield c
    c.close()
