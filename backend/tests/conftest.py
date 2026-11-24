import pytest

from tests.fake_ha import FakeHA


@pytest.fixture
async def fake_ha():
    ha = FakeHA()
    await ha.start()
    yield ha
    await ha.stop()
