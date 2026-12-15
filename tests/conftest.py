from dataclasses import dataclass

import pytest

from marketplace_vault.demo import Demo

PRODUCT_A = 101
PRODUCT_B = 102
ORDER_NUMBER = 901


@dataclass
class Clock:
    now: float = 1000

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def demo(tmp_path, clock):
    return Demo(tmp_path / "demo", clock, seed=False)


@pytest.fixture
def store(demo):
    demo.store.ttl = 60
    with demo.store.db.keep_wal_open():
        yield demo.store
