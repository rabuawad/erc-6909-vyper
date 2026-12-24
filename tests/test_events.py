"""Event conformance: the ABI matches EIP-6909, and each call logs the right values."""

import boa
import pytest

ZERO = "0x" + "00" * 20


def logs(contract):
    """`[(event name, *arguments), ...]` for the last call made to `contract`."""
    # boa's decoded logs start with the emitting address, which is always `contract`.
    return [(type(log).__name__, *log[1:]) for log in contract.get_logs()]


@pytest.mark.parametrize(
    "event,arguments",
    [
        # EIP-6909
        ("Transfer", "address, address indexed, address indexed, uint256 indexed, uint256"),
        ("OperatorSet", "address indexed, address indexed, bool"),
        ("Approval", "address indexed, address indexed, uint256 indexed, uint256"),
        # ERC-1155
        ("URI", "string, uint256 indexed"),
        # This implementation
        ("ERC6909MetadataSet", "uint256 indexed, string, string, uint8"),
        ("RoleMinterChanged", "address indexed, bool"),
    ],
)  # fmt: skip
def test_event_abi(erc6909_contract, event, arguments):
    [abi] = [e for e in erc6909_contract.abi if e.get("name") == event]
    assert arguments == ", ".join(
        i["type"] + (" indexed" if i["indexed"] else "") for i in abi["inputs"]
    )


@pytest.mark.parametrize("amount", [0, 7])
def test_transfer(create_token, erc6909_contract, owner, alice, amount):
    token_id = create_token("T", "T", 18)
    with boa.env.prank(owner):
        erc6909_contract.transfer(alice, token_id, amount)
    assert logs(erc6909_contract) == [
        ("Transfer", owner, owner, alice, token_id, amount)
    ]


def test_transfer_from_with_allowance_reports_spender_as_caller(
    create_token, erc6909_contract, owner, alice, accounts
):
    token_id = create_token("T", "T", 18)
    spender = accounts[0]
    with boa.env.prank(owner):
        erc6909_contract.approve(spender, token_id, 10)
    with boa.env.prank(spender):
        erc6909_contract.transferFrom(owner, alice, token_id, 4)
    assert logs(erc6909_contract) == [
        ("Approval", owner, spender, token_id, 6),
        ("Transfer", spender, owner, alice, token_id, 4),
    ]


@pytest.mark.parametrize("path", ["operator", "infinite_allowance", "self"])
def test_transfer_from_without_allowance_spend_logs_only_transfer(
    create_token, erc6909_contract, owner, alice, accounts, path
):
    token_id = create_token("T", "T", 18)
    caller = owner if path == "self" else accounts[0]
    with boa.env.prank(owner):
        if path == "operator":
            erc6909_contract.setOperator(caller, True)
        elif path == "infinite_allowance":
            erc6909_contract.approve(caller, token_id, 2**256 - 1)
    with boa.env.prank(caller):
        erc6909_contract.transferFrom(owner, alice, token_id, 4)
    assert logs(erc6909_contract) == [("Transfer", caller, owner, alice, token_id, 4)]


def test_approve(erc6909_contract, owner, alice):
    with boa.env.prank(owner):
        erc6909_contract.approve(alice, 3, 55)
    assert logs(erc6909_contract) == [("Approval", owner, alice, 3, 55)]


@pytest.mark.parametrize("approved", [True, False])
def test_set_operator(erc6909_contract, owner, alice, approved):
    with boa.env.prank(owner):
        erc6909_contract.setOperator(alice, approved)
    assert logs(erc6909_contract) == [("OperatorSet", owner, alice, approved)]


def test_mint_reports_the_minter_as_caller(erc6909_contract, owner, alice):
    with boa.env.prank(owner):
        token_id = erc6909_contract.create("T", "T", 18)
        erc6909_contract.mint(alice, token_id, 9)
    assert logs(erc6909_contract) == [("Transfer", owner, ZERO, alice, token_id, 9)]


def test_burn(create_token, erc6909_contract, owner):
    token_id = create_token("T", "T", 18)
    with boa.env.prank(owner):
        erc6909_contract.burn(token_id, 9)
    assert logs(erc6909_contract) == [("Transfer", owner, owner, ZERO, token_id, 9)]


def test_burn_from_reports_the_spender_as_caller(
    create_token, erc6909_contract, owner, alice
):
    token_id = create_token("T", "T", 18)
    with boa.env.prank(owner):
        erc6909_contract.approve(alice, token_id, 10)
    with boa.env.prank(alice):
        erc6909_contract.burn_from(owner, token_id, 4)
    assert logs(erc6909_contract) == [
        ("Approval", owner, alice, token_id, 6),
        ("Transfer", alice, owner, ZERO, token_id, 4),
    ]


def test_create(erc6909_contract, owner):
    with boa.env.prank(owner):
        token_id = erc6909_contract.create("Name", "SYM", 6)
    assert logs(erc6909_contract) == [
        ("ERC6909MetadataSet", token_id, "Name", "SYM", 6)
    ]


@pytest.mark.parametrize("segment", ["x.json", ""])
def test_set_token_uri_logs_the_resulting_uri(erc6909_contract, owner, segment):
    with boa.env.prank(owner):
        token_id = erc6909_contract.create("T", "T", 18)
        erc6909_contract.set_token_uri(token_id, segment)
    [event] = logs(erc6909_contract)
    assert event == ("URI", erc6909_contract.tokenURI(token_id), token_id)


@pytest.mark.parametrize("status", [True, False])
def test_set_minter(erc6909_contract, owner, alice, status):
    with boa.env.prank(owner):
        erc6909_contract.set_minter(alice, status)
    assert logs(erc6909_contract) == [("RoleMinterChanged", alice, status)]


def test_transfer_ownership(erc6909_contract, owner, alice):
    with boa.env.prank(owner):
        erc6909_contract.transfer_ownership(alice)
    assert logs(erc6909_contract) == [("OwnershipTransferStarted", owner, alice)]
    with boa.env.prank(alice):
        erc6909_contract.accept_ownership()
    assert logs(erc6909_contract) == [
        ("RoleMinterChanged", owner, False),
        ("OwnershipTransferred", owner, alice),
        ("RoleMinterChanged", alice, True),
    ]


def test_renounce_ownership(erc6909_contract, owner):
    with boa.env.prank(owner):
        erc6909_contract.renounce_ownership()
    assert logs(erc6909_contract) == [
        ("RoleMinterChanged", owner, False),
        ("OwnershipTransferred", owner, ZERO),
    ]


def test_renounce_minter(erc6909_contract, owner, alice):
    with boa.env.prank(owner):
        erc6909_contract.set_minter(alice, True)
    with boa.env.prank(alice):
        erc6909_contract.renounce_minter()
    assert logs(erc6909_contract) == [("RoleMinterChanged", alice, False)]
