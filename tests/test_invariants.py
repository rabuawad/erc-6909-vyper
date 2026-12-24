"""Stateful invariant tests.

Hypothesis drives random call sequences against the contract and against a small
Python model of it. Every call must succeed or revert exactly as the model predicts,
and the invariants must hold after every step. Tokens and roles have a machine each,
so that neither uses up the other's steps.
"""

from collections import defaultdict
from itertools import permutations

import boa
from boa.test import strategy
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    rule,
)

from mocks import erc6909_mock

MAX_UINT256 = 2**256 - 1
ZERO_ADDRESS = "0x" + "00" * 20

NO_ALLOWANCE = "erc6909: insufficient allowance"
NOT_MINTER = "erc6909: access is denied"
NO_SUCH_ID = "erc6909: id does not exist"
NOT_OWNER = "ownable: caller is not the owner"
NOT_PENDING_OWNER = "ownable_2step: caller is not the new owner"
IS_OWNER = "erc6909: minter is owner address"

# Holder, spender and recipient. A small cast makes calls collide more often.
ACTORS = [boa.env.generate_address() for _ in range(3)]
IDS = [0, 1]

actors = st.sampled_from(ACTORS)
mostly_owner = st.one_of(st.just(ACTORS[0]), actors)  # ACTORS[0] deploys the token
ids = st.sampled_from(IDS)
ids_or_none = st.sampled_from([*IDS, None])  # None: the first id that does not exist


def up_to(limit):
    """Amounts that mostly fit in `limit`, so that most calls succeed."""
    return st.one_of(
        strategy("uint256", min_value=min(1, limit), max_value=max(1, limit // 4)),
        strategy("uint256", max_value=limit),
        st.sampled_from([0, limit, min(limit + 1, MAX_UINT256), MAX_UINT256]),
    )


class Machine(RuleBasedStateMachine):
    def __init__(self):
        super().__init__()
        self.owner = ACTORS[0]
        with boa.env.prank(self.owner):
            self.token = erc6909_mock.deploy("https://a.b/", "")

    def call(self, sender, error, method, *args):
        """Call `method`; expect `error` as the revert reason, or success if None."""
        with boa.env.prank(sender):
            if error is None:
                return getattr(self.token, method)(*args)
            with boa.reverts(error):  # also matches compiler reasons like "safeadd"
                getattr(self.token, method)(*args)


class TokenMachine(Machine):
    def __init__(self):
        super().__init__()
        self.balances = defaultdict(int)  # (holder, id)
        self.allowances = defaultdict(int)  # (holder, spender, id)
        self.operators = set()  # (holder, operator)
        self.metadata = []
        self.uris = {}

    @initialize(data=st.data())
    def seed(self, data):
        with boa.env.prank(self.owner):
            for id in IDS:
                self.metadata.append((f"Token {id}", f"T{id}", 18))
                assert self.token.create(*self.metadata[id]) == id
                for actor in ACTORS:
                    amount = data.draw(strategy("uint256", min_value=1, max_value=1000))
                    self.token.mint(actor, id, amount)
                    self.balances[actor, id] = amount

        # Start with some approvals, or most delegated calls would only revert.
        for holder, spender in permutations(ACTORS, 2):
            if data.draw(st.integers(0, 3)) == 0:
                self.set_operator(holder, spender, True)
            for id in IDS:
                amount = data.draw(st.sampled_from([0, 500, MAX_UINT256]))
                self.set_allowance(holder, spender, id, amount)

    # --- helpers ---

    def supply(self, id):
        return sum(self.balances[a, id] for a in ACTORS)

    def set_operator(self, holder, operator, approved):
        assert self.call(holder, None, "setOperator", operator, approved) is True
        (self.operators.add if approved else self.operators.discard)((holder, operator))

    def set_allowance(self, holder, spender, id, amount):
        assert self.call(holder, None, "approve", spender, id, amount) is True
        self.allowances[holder, spender, id] = amount

    def spend(self, holder, spender, id, amount):
        if self.allowances[holder, spender, id] != MAX_UINT256:
            self.allowances[holder, spender, id] -= amount

    # --- token rules ---

    @rule(sender=actors, to=actors, id=ids, data=st.data())
    def transfer(self, sender, to, id, data):
        balance = self.balances[sender, id]
        amount = data.draw(up_to(balance))
        error = None
        if balance < amount:
            error = "erc6909: transfer amount exceeds balance"
        result = self.call(sender, error, "transfer", to, id, amount)
        if error is None:
            assert result is True
            self.balances[sender, id] -= amount
            self.balances[to, id] += amount

    @rule(sender=actors, holder=actors, to=actors, id=ids, data=st.data())
    def transfer_from(self, sender, holder, to, id, data):
        balance = self.balances[holder, id]
        allowance = self.allowances[holder, sender, id]
        trusted = sender == holder or (holder, sender) in self.operators
        amount = data.draw(up_to(balance if trusted else min(balance, allowance)))
        error = None
        if not trusted and allowance < amount:
            error = NO_ALLOWANCE
        elif balance < amount:
            error = "erc6909: transfer amount exceeds balance"
        result = self.call(sender, error, "transferFrom", holder, to, id, amount)
        if error is None:
            assert result is True
            if not trusted:
                self.spend(holder, sender, id, amount)
            self.balances[holder, id] -= amount
            self.balances[to, id] += amount

    @rule(sender=actors, spender=actors, id=ids, data=st.data())
    def approve(self, sender, spender, id, data):
        amount = data.draw(up_to(self.balances[sender, id]))
        self.set_allowance(sender, spender, id, amount)

    @rule(sender=actors, operator=actors, approved=strategy("bool"))
    def approve_operator(self, sender, operator, approved):
        self.set_operator(sender, operator, approved)

    @rule(sender=actors, id=ids, data=st.data())
    def burn(self, sender, id, data):
        balance = self.balances[sender, id]
        amount = data.draw(up_to(balance))
        error = None
        if balance < amount:
            error = "erc6909: burn amount exceeds balance"
        self.call(sender, error, "burn", id, amount)
        if error is None:
            self.balances[sender, id] -= amount

    @rule(sender=actors, holder=actors, id=ids, data=st.data())
    def burn_from(self, sender, holder, id, data):
        balance = self.balances[holder, id]
        allowance = self.allowances[holder, sender, id]
        trusted = sender == holder or (holder, sender) in self.operators
        amount = data.draw(up_to(balance if trusted else min(balance, allowance)))
        error = None
        if not trusted and allowance < amount:
            error = NO_ALLOWANCE
        elif balance < amount:
            error = "erc6909: burn amount exceeds balance"
        self.call(sender, error, "burn_from", holder, id, amount)
        if error is None:
            if not trusted:
                self.spend(holder, sender, id, amount)
            self.balances[holder, id] -= amount

    # --- minter rules (the owner is the only minter here) ---

    @rule(sender=mostly_owner, to=actors, id=ids_or_none, data=st.data())
    def mint(self, sender, to, id, data):
        if id is None:
            id = len(self.metadata)
        headroom = MAX_UINT256 - self.supply(id)
        amount = data.draw(up_to(headroom))
        error = None
        if sender != self.owner:
            error = NOT_MINTER
        elif id == len(self.metadata):
            error = NO_SUCH_ID
        elif amount > headroom:
            error = "safeadd"
        self.call(sender, error, "mint", to, id, amount)
        if error is None:
            self.balances[to, id] += amount

    @rule(
        sender=mostly_owner,
        name=strategy("string", max_size=32, alphabet="abc"),
        symbol=strategy("string", max_size=32, alphabet="XYZ"),
        decimals=strategy("uint8"),
    )
    def create(self, sender, name, symbol, decimals):
        error = None if sender == self.owner else NOT_MINTER
        result = self.call(sender, error, "create", name, symbol, decimals)
        if error is None:
            assert result == len(self.metadata)
            self.metadata.append((name, symbol, decimals))

    @rule(
        sender=mostly_owner,
        id=ids_or_none,
        uri=strategy("string", max_size=432, alphabet="abc/"),
    )
    def set_token_uri(self, sender, id, uri):
        if id is None:
            id = len(self.metadata)
        error = None
        if sender != self.owner:
            error = NOT_MINTER
        elif id == len(self.metadata):
            error = NO_SUCH_ID
        self.call(sender, error, "set_token_uri", id, uri)
        if error is None:
            self.uris[id] = uri

    # --- invariants ---

    @invariant()
    def balances_match_the_model_and_sum_to_the_supply(self):
        # The model only moves balances on authorised calls, so a match also means
        # that no balance moved without authorisation.
        for id in IDS:
            balances = [self.token.balanceOf(a, id) for a in ACTORS]
            assert balances == [self.balances[a, id] for a in ACTORS]
            supply = self.token.totalSupply(id)
            assert sum(balances) == supply
            assert self.token.balanceOf(ZERO_ADDRESS, id) == 0

    # Checked once per sequence, not after every step, to keep the suite fast.
    def teardown(self):
        self.check_approvals_match_the_model()
        self.check_metadata_never_changes_and_uris_follow_the_model()

    def check_approvals_match_the_model(self):
        for a in ACTORS:
            for b in ACTORS:
                assert self.token.isOperator(a, b) is ((a, b) in self.operators)
                for id in IDS:
                    assert self.token.allowance(a, b, id) == self.allowances[a, b, id]

    def check_metadata_never_changes_and_uris_follow_the_model(self):
        assert self.token.next_id() == len(self.metadata)
        assert self.token.exists(len(self.metadata) - 1) is True
        assert self.token.exists(len(self.metadata)) is False
        for id in {*IDS, len(self.metadata) - 1}:
            stored = (
                self.token.name(id),
                self.token.symbol(id),
                self.token.decimals(id),
            )
            assert stored == self.metadata[id]
            assert self.token.tokenURI(id) == f"https://a.b/{self.uris.get(id) or id}"


class RolesMachine(Machine):
    def __init__(self):
        super().__init__()
        self.pending_owner = ZERO_ADDRESS
        self.minters = {self.owner}

    def pick(self, data, account):
        """Usually `account`, so that most calls succeed; sometimes anyone."""
        if account == ZERO_ADDRESS:
            return data.draw(actors)
        return data.draw(st.one_of(st.just(account), actors))

    @rule(data=st.data(), minter=actors, status=strategy("bool"))
    def set_minter(self, data, minter, status):
        sender = self.pick(data, self.owner)
        error = None
        if sender != self.owner:
            error = NOT_OWNER
        elif minter == self.owner:
            error = IS_OWNER
        self.call(sender, error, "set_minter", minter, status)
        if error is None:
            (self.minters.add if status else self.minters.discard)(minter)

    @rule(sender=actors)
    def renounce_minter(self, sender):
        error = None
        if sender not in self.minters:
            error = NOT_MINTER
        elif sender == self.owner:
            error = IS_OWNER
        self.call(sender, error, "renounce_minter")
        if error is None:
            self.minters.discard(sender)

    @rule(data=st.data(), new_owner=st.sampled_from([*ACTORS, ZERO_ADDRESS]))
    def transfer_ownership(self, data, new_owner):
        sender = self.pick(data, self.owner)
        error = None if sender == self.owner else NOT_OWNER
        self.call(sender, error, "transfer_ownership", new_owner)
        if error is None:
            self.pending_owner = new_owner

    @rule(data=st.data())
    def accept_ownership(self, data):
        sender = self.pick(data, self.pending_owner)
        error = None if sender == self.pending_owner else NOT_PENDING_OWNER
        self.call(sender, error, "accept_ownership")
        if error is None:
            self.minters.discard(self.owner)
            self.minters.add(sender)
            self.owner, self.pending_owner = sender, ZERO_ADDRESS

    @rule(sender=actors)
    def renounce_ownership(self, sender):
        error = None if sender == self.owner else NOT_OWNER
        self.call(sender, error, "renounce_ownership")
        if error is None:
            self.minters.discard(sender)
            self.owner = self.pending_owner = ZERO_ADDRESS

    @invariant()
    def roles_match_the_model(self):
        # So nobody gains a role before accepting, or after a cancelled transfer.
        assert self.token.owner() == self.owner
        assert self.token.pending_owner() == self.pending_owner
        for a in ACTORS:
            assert self.token.is_minter(a) is (a in self.minters)

    @invariant()
    def a_live_owner_is_always_a_minter(self):
        assert self.owner == ZERO_ADDRESS or self.token.is_minter(self.owner)

    @invariant()
    def an_ownerless_contract_stays_ownerless(self):
        if self.owner == ZERO_ADDRESS:
            assert self.token.pending_owner() == ZERO_ADDRESS


TestTokenInvariants = TokenMachine.TestCase
TestTokenInvariants.settings = settings(
    max_examples=50, stateful_step_count=30, deadline=None
)

TestRoleInvariants = RolesMachine.TestCase
TestRoleInvariants.settings = settings(
    max_examples=100, stateful_step_count=20, deadline=None
)
