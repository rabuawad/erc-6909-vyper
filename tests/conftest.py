import pytest
import boa
from script.deploy import deploy


# boa's pytest plugin anchors every test, so fixtures need no manual cleanup.
@pytest.fixture
def accounts():
    return [boa.env.generate_address() for _ in range(10)]


@pytest.fixture
def alice():
    return boa.env.generate_address("alice")


@pytest.fixture
def owner():
    return boa.env.generate_address("owner")


@pytest.fixture
def non_minter():
    return boa.env.generate_address("non_minter")


@pytest.fixture
def erc6909_contract(owner):
    with boa.env.prank(owner):
        return deploy()


@pytest.fixture
def create_token(owner, erc6909_contract):
    def _create_token(name, symbol, decimals):
        with boa.env.prank(owner):
            token_id = erc6909_contract.create(name, symbol, decimals)
            erc6909_contract.mint(owner, token_id, 1000)
            return token_id

    return _create_token
