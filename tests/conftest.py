import pytest

from nutrimap_registry_prototype import db


@pytest.fixture
def conn():
    connection = db.create(":memory:")
    yield connection
    connection.close()
