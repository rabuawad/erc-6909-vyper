import boa
import pytest
from boa.test import strategy
from eth_utils import function_signature_to_4byte_selector
from hypothesis import given, settings
from hypothesis import strategies as st

from mocks import erc6909_mock
from script.deploy import base_uri, contract_uri

MAX_UINT256 = 2**256 - 1


# ERC-165 ids from erc6909._SUPPORTED_INTERFACES
ERC165_ID = 0x01FFC9A7
ERC6909_ID = 0x0F632FB3
ERC6909_CONTENT_URI_ID = 0x20D88258
ERC6909_METADATA_ID = 0x71ABC795
ERC6909_TOKEN_SUPPLY_ID = 0xBD85B039


def test_create_token(create_token, erc6909_contract, owner):
    token_id = create_token("Test Token", "TEST", 18)
    assert token_id == 0
    assert erc6909_contract.name(token_id) == "Test Token"
    assert erc6909_contract.symbol(token_id) == "TEST"
    assert erc6909_contract.decimals(token_id) == 18
    assert erc6909_contract.totalSupply(token_id) == 1000
    assert erc6909_contract.exists(token_id) is True
    assert erc6909_contract.balanceOf(owner, token_id) == 1000


def test_transfer_token(create_token, erc6909_contract, owner, accounts):
    token_id = create_token("Test Token", "TEST", 18)
    assert erc6909_contract.totalSupply(token_id) == 1000
    assert erc6909_contract.exists(token_id) is True
    assert erc6909_contract.balanceOf(owner, token_id) == 1000

    for i, account in enumerate(accounts):
        assert erc6909_contract.balanceOf(account, token_id) == 0
        with boa.env.prank(owner):
            assert erc6909_contract.transfer(account, token_id, 100) is True
        assert erc6909_contract.balanceOf(account, token_id) == 100
        expected_balance = 1000 - ((i + 1) * 100)
        assert erc6909_contract.balanceOf(owner, token_id) == expected_balance

    assert erc6909_contract.balanceOf(owner, token_id) == 0


def test_approve_token(create_token, erc6909_contract, owner, accounts, alice):
    token_id = create_token("Test Token", "TEST", 18)
    assert erc6909_contract.totalSupply(token_id) == 1000
    assert erc6909_contract.exists(token_id) is True
    assert erc6909_contract.balanceOf(owner, token_id) == 1000

    alice_balance = 0
    for account in accounts:
        assert erc6909_contract.allowance(owner, account, token_id) == 0

        amount = 100
        with boa.env.prank(owner):
            assert erc6909_contract.approve(account, token_id, amount)

        with boa.env.prank(account):
            assert erc6909_contract.transferFrom(owner, alice, token_id, amount)
            assert erc6909_contract.allowance(owner, account, token_id) == 0

            alice_balance += amount
            assert erc6909_contract.balanceOf(alice, token_id) == alice_balance


def test_set_operator(create_token, erc6909_contract, owner, alice):
    token_id = None
    with boa.env.prank(owner):
        assert erc6909_contract.setOperator(alice, True)
        token_id = create_token("Test Token", "TEST", 18)

    assert erc6909_contract.allowance(owner, alice, token_id) == 0

    initial_balance = erc6909_contract.balanceOf(owner, token_id)
    with boa.env.prank(alice):
        assert (
            erc6909_contract.transferFrom(owner, alice, token_id, initial_balance)
            is True
        )

    assert erc6909_contract.isOperator(owner, alice) is True
    assert erc6909_contract.balanceOf(alice, token_id) == initial_balance
    assert erc6909_contract.balanceOf(owner, token_id) == 0


def test_transfer_from_without_allowance(create_token, erc6909_contract, owner, alice):
    token_id = None
    with boa.env.prank(owner):
        token_id = create_token("Test Token", "TEST", 18)

    assert erc6909_contract.allowance(owner, alice, token_id) == 0

    initial_balance = erc6909_contract.balanceOf(owner, token_id)
    with boa.env.prank(alice):
        with boa.reverts("erc6909: insufficient allowance"):
            erc6909_contract.transferFrom(owner, alice, token_id, initial_balance)

    assert erc6909_contract.balanceOf(alice, token_id) == 0
    assert erc6909_contract.balanceOf(owner, token_id) == initial_balance


def test_create_sequential_ids_increment(erc6909_contract, owner):
    with boa.env.prank(owner):
        assert erc6909_contract.create("T0", "0", 0) == 0
        assert erc6909_contract.create("T1", "1", 0) == 1
        assert erc6909_contract.create("T2", "2", 0) == 2


def test_exists_from_creation_on_regardless_of_supply(erc6909_contract, owner):
    assert erc6909_contract.exists(0) is False
    with boa.env.prank(owner):
        token_id = erc6909_contract.create("Empty", "E", 18)
        assert erc6909_contract.exists(token_id) is True
        assert erc6909_contract.exists(token_id + 1) is False
        assert erc6909_contract.totalSupply(token_id) == 0
        erc6909_contract.mint(owner, token_id, 1)
        erc6909_contract.burn(token_id, 1)
    assert erc6909_contract.totalSupply(token_id) == 0
    assert erc6909_contract.exists(token_id) is True


def test_two_tokens_independent_balances(create_token, erc6909_contract, owner, alice):
    t0 = create_token("A", "A", 18)
    t1 = create_token("B", "B", 18)
    assert t0 == 0
    assert t1 == 1
    with boa.env.prank(owner):
        assert erc6909_contract.transfer(alice, t0, 100) is True
    assert erc6909_contract.balanceOf(owner, t0) == 900
    assert erc6909_contract.balanceOf(alice, t0) == 100
    assert erc6909_contract.balanceOf(owner, t1) == 1000
    assert erc6909_contract.balanceOf(alice, t1) == 0


def test_transfer_to_zero_address_reverts(create_token, erc6909_contract, owner):
    token_id = create_token("T", "T", 18)
    with boa.env.prank(owner):
        with boa.reverts("erc6909: transfer to the zero address"):
            erc6909_contract.transfer(boa.eval("empty(address)"), token_id, 1)


def test_transfer_amount_exceeds_balance_reverts(
    create_token, erc6909_contract, owner, alice
):
    token_id = create_token("T", "T", 18)
    with boa.env.prank(owner):
        with boa.reverts("erc6909: transfer amount exceeds balance"):
            erc6909_contract.transfer(alice, token_id, 10**24)


def test_transfer_from_by_owner_without_allowance_succeeds(
    create_token, erc6909_contract, owner, alice
):
    token_id = create_token("T", "T", 18)
    assert erc6909_contract.allowance(owner, owner, token_id) == 0
    with boa.env.prank(owner):
        assert erc6909_contract.transferFrom(owner, alice, token_id, 50) is True
    assert erc6909_contract.balanceOf(alice, token_id) == 50
    assert erc6909_contract.balanceOf(owner, token_id) == 950


def test_transfer_from_zero_owner_zero_amount_reverts(
    create_token, erc6909_contract, owner, alice
):
    token_id = create_token("T", "T", 18)
    with boa.env.prank(alice):
        # _spend_allowance → _approve with owner == zero
        with boa.reverts("erc6909: approve from the zero address"):
            erc6909_contract.transferFrom(
                boa.eval("empty(address)"), alice, token_id, 0
            )


def test_approve_zero_spender_reverts(create_token, erc6909_contract, owner):
    token_id = create_token("T", "T", 18)
    with boa.env.prank(owner):
        with boa.reverts("erc6909: approve to the zero address"):
            erc6909_contract.approve(boa.eval("empty(address)"), token_id, 1)


def test_partial_allowance_decrements_on_transfer_from(
    create_token, erc6909_contract, owner, alice
):
    token_id = create_token("T", "T", 18)
    with boa.env.prank(owner):
        erc6909_contract.approve(alice, token_id, 100)
    with boa.env.prank(alice):
        assert erc6909_contract.transferFrom(owner, alice, token_id, 60) is True
    assert erc6909_contract.allowance(owner, alice, token_id) == 40


def test_infinite_allowance_not_decremented_two_transfer_froms(
    create_token, erc6909_contract, owner, alice, accounts
):
    token_id = create_token("T", "T", 18)
    spender = accounts[0]
    with boa.env.prank(owner):
        erc6909_contract.approve(spender, token_id, boa.eval("max_value(uint256)"))
    with boa.env.prank(spender):
        assert erc6909_contract.transferFrom(owner, alice, token_id, 100) is True
        assert erc6909_contract.transferFrom(owner, alice, token_id, 100) is True
    assert erc6909_contract.allowance(owner, spender, token_id) == boa.eval(
        "max_value(uint256)"
    )


def test_set_operator_false_transfer_from_reverts(
    create_token, erc6909_contract, owner, alice
):
    with boa.env.prank(owner):
        assert erc6909_contract.setOperator(alice, True)
    token_id = create_token("T", "T", 18)
    bal = erc6909_contract.balanceOf(owner, token_id)
    with boa.env.prank(owner):
        assert erc6909_contract.setOperator(alice, False)
    assert erc6909_contract.isOperator(owner, alice) is False
    with boa.env.prank(alice):
        with boa.reverts("erc6909: insufficient allowance"):
            erc6909_contract.transferFrom(owner, alice, token_id, bal)


def test_burn_reduces_balance_and_total_supply(create_token, erc6909_contract, owner):
    token_id = create_token("T", "T", 18)
    with boa.env.prank(owner):
        erc6909_contract.burn(token_id, 200)
    assert erc6909_contract.balanceOf(owner, token_id) == 800
    assert erc6909_contract.totalSupply(token_id) == 800


def test_burn_amount_exceeds_balance_reverts(create_token, erc6909_contract, owner):
    token_id = create_token("T", "T", 18)
    with boa.env.prank(owner):
        with boa.reverts("erc6909: burn amount exceeds balance"):
            erc6909_contract.burn(token_id, 10**24)


def test_burn_from_with_allowance_succeeds(
    create_token, erc6909_contract, owner, alice
):
    token_id = create_token("T", "T", 18)
    with boa.env.prank(owner):
        erc6909_contract.approve(alice, token_id, 300)
    with boa.env.prank(alice):
        erc6909_contract.burn_from(owner, token_id, 100)
    assert erc6909_contract.balanceOf(owner, token_id) == 900
    assert erc6909_contract.totalSupply(token_id) == 900
    assert erc6909_contract.allowance(owner, alice, token_id) == 200


def test_burn_from_without_allowance_reverts(
    create_token, erc6909_contract, owner, alice
):
    token_id = create_token("T", "T", 18)
    with boa.env.prank(alice):
        with boa.reverts("erc6909: insufficient allowance"):
            erc6909_contract.burn_from(owner, token_id, 1)


@pytest.mark.parametrize("call", ["create", "mint_zero", "set_token_uri"])
def test_non_minter_reverts_access_denied(erc6909_contract, owner, non_minter, call):
    with boa.env.prank(owner):
        tid = erc6909_contract.create("Seed", "S", 18)
        erc6909_contract.mint(owner, tid, 1)

    with boa.env.prank(non_minter):
        with boa.reverts("erc6909: access is denied"):
            if call == "create":
                erc6909_contract.create("X", "X", 18)
            elif call == "mint_zero":
                erc6909_contract.mint(non_minter, tid, 1)
            elif call == "set_token_uri":
                erc6909_contract.set_token_uri(tid, "/x")


def test_set_minter_by_owner_allows_create_and_mint(
    erc6909_contract, owner, non_minter
):
    with boa.env.prank(owner):
        erc6909_contract.set_minter(non_minter, True)
    with boa.env.prank(non_minter):
        tid = erc6909_contract.create("Nm", "N", 18)
        erc6909_contract.mint(non_minter, tid, 42)
    assert erc6909_contract.balanceOf(non_minter, tid) == 42
    assert erc6909_contract.is_minter(non_minter) is True


def test_set_minter_by_non_owner_reverts(erc6909_contract, owner, alice, non_minter):
    with boa.env.prank(alice):
        with boa.reverts("ownable: caller is not the owner"):
            erc6909_contract.set_minter(non_minter, True)


def test_set_minter_zero_address_reverts(erc6909_contract, owner):
    with boa.env.prank(owner):
        with boa.reverts("erc6909: minter is the zero address"):
            erc6909_contract.set_minter(boa.eval("empty(address)"), True)


def test_set_minter_owner_address_reverts(erc6909_contract, owner):
    with boa.env.prank(owner):
        with boa.reverts("erc6909: minter is owner address"):
            erc6909_contract.set_minter(owner, True)


def test_mint_to_zero_address_reverts(erc6909_contract, owner):
    with boa.env.prank(owner):
        tid = erc6909_contract.create("Z", "Z", 18)
        with boa.reverts("erc6909: mint to the zero address"):
            erc6909_contract.mint(boa.eval("empty(address)"), tid, 1)


def test_contract_uri_matches_deploy(erc6909_contract):
    assert erc6909_contract.contractURI() == contract_uri


def test_token_uri_fallback_base_plus_id_str(erc6909_contract):
    # id 99 never minted; no per-token URI set -> base_uri + decimal string of id
    expected = f"{base_uri}99"
    assert erc6909_contract.tokenURI(99) == expected


def _bytes4(x: int) -> bytes:
    return x.to_bytes(4, "big")


@pytest.mark.parametrize(
    "interface_id,expected",
    [
        (ERC165_ID, True),
        (ERC6909_ID, True),
        (ERC6909_CONTENT_URI_ID, True),
        (ERC6909_METADATA_ID, True),
        (ERC6909_TOKEN_SUPPLY_ID, True),
        (0xDEADBEEF, False),
    ],
)
def test_supports_interface(erc6909_contract, interface_id, expected):
    assert erc6909_contract.supportsInterface(_bytes4(interface_id)) is expected


def test_create_initializes_metadata_without_mint(erc6909_contract, owner):
    with boa.env.prank(owner):
        token_id = erc6909_contract.create("Meta", "M", 9)
    assert token_id == 0
    assert erc6909_contract.name(token_id) == "Meta"
    assert erc6909_contract.symbol(token_id) == "M"
    assert erc6909_contract.decimals(token_id) == 9
    assert erc6909_contract.exists(token_id) is True
    assert erc6909_contract.totalSupply(token_id) == 0


def test_transfer_ownership_changes_nothing_until_accepted(
    erc6909_contract, owner, alice
):
    with boa.env.prank(owner):
        erc6909_contract.transfer_ownership(alice)

    assert erc6909_contract.pending_owner() == alice
    assert erc6909_contract.owner() == owner
    assert erc6909_contract.is_minter(owner) is True
    assert erc6909_contract.is_minter(alice) is False
    with boa.env.prank(alice):
        with boa.reverts("ownable: caller is not the owner"):
            erc6909_contract.set_minter(alice, True)


def test_accept_ownership_moves_owner_and_minter_roles(erc6909_contract, owner, alice):
    with boa.env.prank(owner):
        erc6909_contract.transfer_ownership(alice)
    with boa.env.prank(alice):
        erc6909_contract.accept_ownership()

    assert erc6909_contract.owner() == alice
    assert erc6909_contract.pending_owner() == boa.eval("empty(address)")
    assert erc6909_contract.is_minter(owner) is False
    assert erc6909_contract.is_minter(alice) is True


def test_accept_ownership_only_by_the_latest_pending_owner(
    erc6909_contract, owner, alice, accounts
):
    not_pending = "ownable_2step: caller is not the new owner"
    with boa.env.prank(alice):
        with boa.reverts(not_pending):
            erc6909_contract.accept_ownership()
    with boa.env.prank(owner):
        erc6909_contract.transfer_ownership(alice)
        erc6909_contract.transfer_ownership(accounts[0])
        with boa.reverts(not_pending):
            erc6909_contract.accept_ownership()
    with boa.env.prank(alice):
        with boa.reverts(not_pending):
            erc6909_contract.accept_ownership()
    with boa.env.prank(accounts[0]):
        erc6909_contract.accept_ownership()
        with boa.reverts(not_pending):
            erc6909_contract.accept_ownership()
    assert erc6909_contract.owner() == accounts[0]


@pytest.mark.parametrize("cancel", ["transfer_to_zero", "renounce"])
def test_cancelled_transfer_can_no_longer_be_accepted(
    erc6909_contract, owner, alice, cancel
):
    zero = boa.eval("empty(address)")
    with boa.env.prank(owner):
        erc6909_contract.transfer_ownership(alice)
        if cancel == "transfer_to_zero":
            erc6909_contract.transfer_ownership(zero)
        else:
            erc6909_contract.renounce_ownership()
    assert erc6909_contract.pending_owner() == zero
    with boa.env.prank(alice):
        with boa.reverts("ownable_2step: caller is not the new owner"):
            erc6909_contract.accept_ownership()
    assert erc6909_contract.owner() == (zero if cancel == "renounce" else owner)
    assert erc6909_contract.is_minter(alice) is False


def test_transfer_ownership_by_non_owner_reverts(erc6909_contract, owner, alice):
    with boa.env.prank(alice):
        with boa.reverts("ownable: caller is not the owner"):
            erc6909_contract.transfer_ownership(alice)


def test_renounce_ownership_clears_owner_and_minter(erc6909_contract, owner):
    assert erc6909_contract.owner() == owner
    assert erc6909_contract.is_minter(owner) is True
    with boa.env.prank(owner):
        erc6909_contract.renounce_ownership()
    assert erc6909_contract.owner() == boa.eval("empty(address)")
    assert erc6909_contract.is_minter(owner) is False


def test_renounce_ownership_by_non_owner_reverts(erc6909_contract, alice):
    with boa.env.prank(alice):
        with boa.reverts("ownable: caller is not the owner"):
            erc6909_contract.renounce_ownership()


# --- balances and allowances -------------------------------------------------


def test_transfer_to_self_keeps_balance_and_supply(
    create_token, erc6909_contract, owner
):
    token_id = create_token("T", "T", 18)
    with boa.env.prank(owner):
        assert erc6909_contract.transfer(owner, token_id, 1000) is True
    assert erc6909_contract.balanceOf(owner, token_id) == 1000
    assert erc6909_contract.totalSupply(token_id) == 1000


def test_transfer_to_self_above_balance_reverts(create_token, erc6909_contract, owner):
    token_id = create_token("T", "T", 18)
    with boa.env.prank(owner):
        with boa.reverts("erc6909: transfer amount exceeds balance"):
            erc6909_contract.transfer(owner, token_id, 1001)


def test_failed_transfer_from_does_not_spend_allowance(
    create_token, erc6909_contract, owner, alice
):
    token_id = create_token("T", "T", 18)
    with boa.env.prank(owner):
        erc6909_contract.approve(alice, token_id, 5000)
    with boa.env.prank(alice):
        with boa.reverts("erc6909: transfer amount exceeds balance"):
            erc6909_contract.transferFrom(owner, alice, token_id, 1001)
    assert erc6909_contract.allowance(owner, alice, token_id) == 5000


def test_approve_overwrites_instead_of_adding(erc6909_contract, owner, alice):
    with boa.env.prank(owner):
        erc6909_contract.approve(alice, 0, 100)
        erc6909_contract.approve(alice, 0, 30)
    assert erc6909_contract.allowance(owner, alice, 0) == 30


def test_allowance_is_scoped_to_id_and_direction(
    create_token, erc6909_contract, owner, alice
):
    t0 = create_token("A", "A", 18)
    t1 = create_token("B", "B", 18)
    with boa.env.prank(owner):
        erc6909_contract.approve(alice, t1, 100)
    assert erc6909_contract.allowance(owner, alice, t1) == 100
    assert erc6909_contract.allowance(owner, alice, t0) == 0
    assert erc6909_contract.allowance(alice, owner, t1) == 0
    with boa.env.prank(alice):
        with boa.reverts("erc6909: insufficient allowance"):
            erc6909_contract.transferFrom(owner, alice, t0, 1)


def test_almost_infinite_allowance_is_decremented(
    create_token, erc6909_contract, owner, alice
):
    token_id = create_token("T", "T", 18)
    with boa.env.prank(owner):
        erc6909_contract.approve(alice, token_id, MAX_UINT256 - 1)
    with boa.env.prank(alice):
        erc6909_contract.transferFrom(owner, alice, token_id, 1)
    assert erc6909_contract.allowance(owner, alice, token_id) == MAX_UINT256 - 2


@pytest.mark.parametrize("caller_is", ["operator", "owner"])
def test_transfer_from_keeps_allowance_for_operator_and_owner(
    create_token, erc6909_contract, owner, alice, caller_is
):
    token_id = create_token("T", "T", 18)
    caller = alice if caller_is == "operator" else owner
    with boa.env.prank(owner):
        erc6909_contract.approve(caller, token_id, 100)
        if caller_is == "operator":
            erc6909_contract.setOperator(caller, True)
    with boa.env.prank(caller):
        erc6909_contract.transferFrom(owner, alice, token_id, 60)
    assert erc6909_contract.allowance(owner, caller, token_id) == 100


def test_operator_is_scoped_to_the_approving_owner(
    create_token, erc6909_contract, owner, alice, accounts
):
    token_id = create_token("T", "T", 18)
    operator, victim = accounts[:2]
    with boa.env.prank(owner):
        erc6909_contract.transfer(victim, token_id, 10)
        erc6909_contract.setOperator(operator, True)
    assert erc6909_contract.isOperator(operator, owner) is False
    with boa.env.prank(operator):
        with boa.reverts("erc6909: insufficient allowance"):
            erc6909_contract.transferFrom(victim, alice, token_id, 1)


# --- burn --------------------------------------------------------------------


def test_burn_full_supply_keeps_the_id_and_its_metadata(
    create_token, erc6909_contract, owner
):
    token_id = create_token("Name", "SYM", 6)
    with boa.env.prank(owner):
        erc6909_contract.burn(token_id, 1000)
    assert erc6909_contract.totalSupply(token_id) == 0
    assert erc6909_contract.name(token_id) == "Name"
    assert create_token("Next", "N", 18) == token_id + 1


def test_burn_from_infinite_allowance_is_not_decremented(
    create_token, erc6909_contract, owner, alice
):
    token_id = create_token("T", "T", 18)
    with boa.env.prank(owner):
        erc6909_contract.approve(alice, token_id, MAX_UINT256)
    with boa.env.prank(alice):
        erc6909_contract.burn_from(owner, token_id, 100)
    assert erc6909_contract.allowance(owner, alice, token_id) == MAX_UINT256


@pytest.mark.parametrize("caller_is", ["operator", "owner"])
def test_burn_from_keeps_allowance_for_operator_and_owner(
    create_token, erc6909_contract, owner, alice, caller_is
):
    token_id = create_token("T", "T", 18)
    caller = alice if caller_is == "operator" else owner
    with boa.env.prank(owner):
        erc6909_contract.approve(caller, token_id, 100)
        if caller_is == "operator":
            erc6909_contract.setOperator(caller, True)
    with boa.env.prank(caller):
        erc6909_contract.burn_from(owner, token_id, 60)
    assert erc6909_contract.balanceOf(owner, token_id) == 940
    assert erc6909_contract.totalSupply(token_id) == 940
    assert erc6909_contract.allowance(owner, caller, token_id) == 100


# --- mint --------------------------------------------------------------------


def test_mint_that_overflows_total_supply_reverts(erc6909_contract, owner, alice):
    with boa.env.prank(owner):
        token_id = erc6909_contract.create("T", "T", 18)
        erc6909_contract.mint(alice, token_id, MAX_UINT256)
        for receiver in (alice, owner):
            with boa.reverts(compiler="safeadd"):
                erc6909_contract.mint(receiver, token_id, 1)
    assert erc6909_contract.balanceOf(alice, token_id) == MAX_UINT256
    assert erc6909_contract.totalSupply(token_id) == MAX_UINT256


def test_internal_mint_is_overflow_safe_for_importers(erc6909_contract, alice):
    # A contract that imports the module can call `_mint` without the minter checks.
    erc6909_contract.eval(f"erc6909._mint({alice}, 0, max_value(uint256))")
    with boa.reverts(compiler="safeadd"):
        erc6909_contract.eval(f"erc6909._mint({alice}, 0, 1)")
    assert erc6909_contract.balanceOf(alice, 0) == MAX_UINT256


def test_mint_requires_a_created_id(erc6909_contract, owner, alice):
    with boa.env.prank(owner):
        with boa.reverts("erc6909: id does not exist"):
            erc6909_contract.mint(alice, 0, 1)
        token_id = erc6909_contract.create("T", "T", 18)
        with boa.reverts("erc6909: id does not exist"):
            erc6909_contract.mint(alice, token_id + 1, 1)
        erc6909_contract.mint(alice, token_id, 1)
    assert erc6909_contract.totalSupply(token_id) == 1


def test_set_token_uri_requires_a_created_id(erc6909_contract, owner):
    with boa.env.prank(owner):
        with boa.reverts("erc6909: id does not exist"):
            erc6909_contract.set_token_uri(0, "x")
        token_id = erc6909_contract.create("T", "T", 18)
        with boa.reverts("erc6909: id does not exist"):
            erc6909_contract.set_token_uri(token_id + 1, "x")
        erc6909_contract.set_token_uri(token_id, "x")
    assert erc6909_contract.tokenURI(token_id) == f"{base_uri}x"


def test_next_id_counts_created_ids(erc6909_contract, owner):
    with boa.env.prank(owner):
        for expected in range(3):
            assert erc6909_contract.next_id() == expected
            assert erc6909_contract.create("T", "T", 18) == expected
    assert erc6909_contract.next_id() == 3


# --- roles -------------------------------------------------------------------


def test_revoked_minter_loses_every_minter_function(erc6909_contract, owner, alice):
    with boa.env.prank(owner):
        token_id = erc6909_contract.create("T", "T", 18)
        erc6909_contract.set_minter(alice, True)
        erc6909_contract.set_minter(alice, False)
    assert erc6909_contract.is_minter(alice) is False
    with boa.env.prank(alice):
        with boa.reverts("erc6909: access is denied"):
            erc6909_contract.create("X", "X", 18)
        with boa.reverts("erc6909: access is denied"):
            erc6909_contract.mint(alice, token_id, 1)
        with boa.reverts("erc6909: access is denied"):
            erc6909_contract.set_token_uri(token_id, "x")


def test_minter_cannot_use_owner_functions(erc6909_contract, owner, alice, accounts):
    with boa.env.prank(owner):
        erc6909_contract.set_minter(alice, True)
    with boa.env.prank(alice):
        with boa.reverts("ownable: caller is not the owner"):
            erc6909_contract.set_minter(accounts[0], True)
        with boa.reverts("ownable: caller is not the owner"):
            erc6909_contract.transfer_ownership(alice)


def test_previous_owner_loses_mint_and_new_owner_can_mint(
    erc6909_contract, owner, alice
):
    with boa.env.prank(owner):
        token_id = erc6909_contract.create("T", "T", 18)
        erc6909_contract.transfer_ownership(alice)
    with boa.env.prank(alice):
        erc6909_contract.accept_ownership()
        erc6909_contract.mint(alice, token_id, 1)
    with boa.env.prank(owner):
        with boa.reverts("erc6909: access is denied"):
            erc6909_contract.mint(owner, token_id, 1)
    assert erc6909_contract.balanceOf(alice, token_id) == 1


def test_transfer_ownership_to_self_keeps_both_roles(erc6909_contract, owner):
    with boa.env.prank(owner):
        erc6909_contract.transfer_ownership(owner)
        erc6909_contract.accept_ownership()
    assert erc6909_contract.owner() == owner
    assert erc6909_contract.is_minter(owner) is True


def test_other_minters_survive_renounced_ownership(erc6909_contract, owner, alice):
    with boa.env.prank(owner):
        token_id = erc6909_contract.create("T", "T", 18)
        erc6909_contract.set_minter(alice, True)
        erc6909_contract.renounce_ownership()
        with boa.reverts("ownable: caller is not the owner"):
            erc6909_contract.set_minter(alice, False)
    with boa.env.prank(alice):
        erc6909_contract.mint(alice, token_id, 1)
        # Nobody else can revoke `alice` anymore, but `alice` can still leave.
        erc6909_contract.renounce_minter()
        with boa.reverts("erc6909: access is denied"):
            erc6909_contract.mint(alice, token_id, 1)
    assert erc6909_contract.is_minter(alice) is False
    assert erc6909_contract.totalSupply(token_id) == 1


def test_renounce_minter_rejects_the_owner_and_non_minters(
    erc6909_contract, owner, alice
):
    with boa.env.prank(owner):
        with boa.reverts("erc6909: minter is owner address"):
            erc6909_contract.renounce_minter()
    with boa.env.prank(alice):
        with boa.reverts("erc6909: access is denied"):
            erc6909_contract.renounce_minter()
    assert erc6909_contract.is_minter(owner) is True


# --- URIs and string bounds --------------------------------------------------


@pytest.mark.parametrize(
    "base,segment,expected",
    [
        ("https://a.b/", None, "https://a.b/0"),
        ("https://a.b/", "x.json", "https://a.b/x.json"),
        ("", None, ""),
        ("", "ipfs://cid/{id}.json", "ipfs://cid/{id}.json"),
        ("https://a.b/{id}.json", None, "https://a.b/{id}.json"),
        ("https://a.b/{id}.json", "ipfs://cid", "ipfs://cid"),
    ],
)
def test_token_uri_combinations(owner, base, segment, expected):
    with boa.env.prank(owner):
        contract = erc6909_mock.deploy(base, "")
        contract.create("T", "T", 18)
        if segment is not None:
            contract.set_token_uri(0, segment)
    assert contract.tokenURI(0) == expected


@settings(max_examples=100, deadline=None)
@given(
    # Pieces of the placeholder, so that near misses such as `{{id}` are common.
    base=st.lists(st.sampled_from(["{id}", "{", "id", "}", "a"]), max_size=20).map(
        "".join
    ),
    id=strategy("uint256"),
)
def test_base_uri_is_a_template_iff_it_contains_the_placeholder(base, id):
    contract = erc6909_mock.deploy(base, "")
    expected = base if base == "" or "{id}" in base else f"{base}{id}"
    assert contract.tokenURI(id) == expected


@pytest.mark.parametrize("position", [0, 38, 76])
def test_placeholder_is_found_anywhere_in_a_full_length_base(position):
    base = "a" * position + "{id}" + "a" * (76 - position)
    assert erc6909_mock.deploy(base, "").tokenURI(1) == base


def test_clearing_token_uri_restores_the_fallback(erc6909_contract, owner):
    with boa.env.prank(owner):
        token_id = erc6909_contract.create("T", "T", 18)
        erc6909_contract.set_token_uri(token_id, "x")
        erc6909_contract.set_token_uri(token_id, "")
    assert erc6909_contract.tokenURI(token_id) == f"{base_uri}{token_id}"


def test_token_uri_at_maximum_lengths(owner):
    base, segment = "b" * 80, "s" * 432
    with boa.env.prank(owner):
        contract = erc6909_mock.deploy(base, "c" * 512)
        assert contract.tokenURI(MAX_UINT256) == f"{base}{MAX_UINT256}"
        contract.create("T", "T", 18)
        contract.set_token_uri(0, segment)
    assert contract.tokenURI(0) == base + segment
    assert contract.contractURI() == "c" * 512


def test_create_string_bounds(erc6909_contract, owner):
    with boa.env.prank(owner):
        token_id = erc6909_contract.create("n" * 32, "s" * 32, 255)
        with boa.reverts():
            erc6909_contract.create("n" * 33, "S", 18)
        with boa.reverts():
            erc6909_contract.create("N", "s" * 33, 18)
    assert erc6909_contract.name(token_id) == "n" * 32
    assert erc6909_contract.symbol(token_id) == "s" * 32
    assert erc6909_contract.decimals(token_id) == 255


@pytest.mark.parametrize(
    "interface_id,signatures",
    [
        (
            ERC6909_ID,
            [
                "balanceOf(address,uint256)",
                "allowance(address,address,uint256)",
                "isOperator(address,address)",
                "transfer(address,uint256,uint256)",
                "transferFrom(address,address,uint256,uint256)",
                "approve(address,uint256,uint256)",
                "setOperator(address,bool)",
            ],
        ),
        (ERC6909_CONTENT_URI_ID, ["contractURI()", "tokenURI(uint256)"]),
        (
            ERC6909_METADATA_ID,
            ["name(uint256)", "symbol(uint256)", "decimals(uint256)"],
        ),
        (ERC6909_TOKEN_SUPPLY_ID, ["totalSupply(uint256)"]),
    ],
)
def test_interface_ids_match_their_selectors(interface_id, signatures):
    computed = 0
    for signature in signatures:
        computed ^= int.from_bytes(function_signature_to_4byte_selector(signature))
    assert computed == interface_id


def test_erc165_rejects_the_invalid_interface_id(erc6909_contract):
    assert erc6909_contract.supportsInterface(b"\xff" * 4) is False
