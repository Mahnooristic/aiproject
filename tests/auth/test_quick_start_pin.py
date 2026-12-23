"""Quick start: the PIN is what protects the account. Name and roll number are known to every classmate."""
from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest

from app.core import clock
from app.modules.auth.schemas import check_pin
from app.modules.auth.service import allow_pin_reset
from database import C

from .conftest import bearer

ME = {"full_name": "Ayesha Khan", "program": "BCS", "batch": "FA26", "roll_number": "7", "section": "A", "pin": "482913"}


async def start(api, **over):
    return await api.post("/auth/quick-start", json=ME | over)


def code(r):
    return r.json()["error"]["code"]


@pytest.mark.parametrize("pin", ["12345", "1234567", "abcdef", "123456", "987654", "111111", "121212", "123123", "890123", ""])
def test_weak_or_malformed_pins_are_refused(pin):
    with pytest.raises(ValueError):
        check_pin(pin)
    assert check_pin(" 482913 ") == "482913"


@pytest.mark.mongodb
async def test_only_the_right_pin_opens_the_account(api, db):
    first = await start(api)
    assert first.status_code == 200, first.text
    uid = first.json()["data"]["user"]["id"]
    assert (await start(api)).json()["data"]["user"]["id"] == uid
    assert (await start(api, full_name="ayesha KHAN")).status_code == 200
    wrong_pin, wrong_name = await start(api, pin="482914"), await start(api, full_name="Someone Else")
    assert code(wrong_pin) == code(wrong_name) == "wrong_pin" and wrong_pin.json()["error"]["message"] == \
        wrong_name.json()["error"]["message"]  # does not reveal which part was wrong
    body = {k: v for k, v in ME.items() if k != "pin"}
    assert (await api.post("/auth/quick-start", json=body)).status_code == 422
    raw = await db[C.USERS].find_one({"_id": uid})
    assert raw["password_hash"].startswith("$argon2id$") and "482913" not in str(raw)
    r = await api.post("/auth/login", json={"login": raw["username"], "password": ME["pin"]})
    assert r.status_code == 401  # no way round the attempt limit


@pytest.mark.mongodb
async def test_wrong_pins_lock_the_account_for_a_while(api, db):
    token = (await start(api)).json()["data"]
    codes = [code(await start(api, pin="482914")) for _ in range(5)]
    assert codes == ["wrong_pin"] * 5
    r = await start(api)  # even the right PIN has to wait
    assert r.status_code == 429 and code(r) == "pin_locked"
    assert (await api.get("/users/me", headers=bearer(token))).status_code == 200  # the owner's phone goes on working
    await db[C.USERS].update_one({"_id": token["user"]["id"]},
                                 {"$set": {"pin_locked_until": clock.utcnow() - timedelta(seconds=1)}})
    assert (await start(api)).status_code == 200


@pytest.mark.mongodb
async def test_parallel_guesses_do_not_beat_the_limit(api):
    await start(api)
    rs = await asyncio.gather(*[start(api, pin=f"4829{i:02d}") for i in range(20, 40)])
    assert sum(code(r) == "wrong_pin" for r in rs) <= 5 and all(r.status_code in (400, 429) for r in rs)


@pytest.mark.mongodb
async def test_change_pin_and_delete_need_the_current_pin(api):
    old = (await start(api)).json()["data"]
    r = await api.put("/users/me/pin", headers=bearer(old), json={"current_pin": "000000", "new_pin": "739204"})
    assert r.status_code == 400 and code(r) == "wrong_pin"
    r = await api.put("/users/me/pin", headers=bearer(old), json={"current_pin": ME["pin"], "new_pin": "739204"})
    assert r.status_code == 200
    new = r.json()["data"]
    assert (await api.get("/users/me", headers=bearer(old))).status_code == 401  # other phones are signed out
    assert code(await start(api)) == "wrong_pin" and (await start(api, pin="739204")).status_code == 200
    r = await api.request("DELETE", "/users/me", headers=bearer(new), json={"password": "quick"})
    assert r.status_code == 400
    r = await api.request("DELETE", "/users/me", headers=bearer(new), json={"password": "739204"})
    assert r.status_code == 200


@pytest.mark.mongodb
async def test_forgotten_pin_and_accounts_from_before_pins(api, db):
    uid = (await start(api)).json()["data"]["user"]["id"]
    await db[C.USERS].update_one({"_id": uid}, {"$unset": {"pin_set": ""}})  # as stored before PINs
    assert code(await start(api, pin="739204")) == "pin_reset_required"  # nobody can claim it
    assert await allow_pin_reset("fa26-bcs-007") is True and await allow_pin_reset("FA26-BCS-999") is False
    assert code(await start(api, pin="739204", full_name="Someone Else")) == "pin_reset_required"
    r = await start(api, pin="739204")
    assert r.status_code == 200 and r.json()["data"]["user"]["id"] == uid
    assert code(await start(api, pin="555123")) == "wrong_pin"  # the reset worked once


@pytest.mark.mongodb
async def test_a_whole_class_can_sign_up_from_one_network(api):
    api.app.state.settings.rate_limit_enabled = True
    try:
        assert {(await start(api, roll_number=str(i))).status_code for i in range(1, 41)} == {200}
    finally:
        api.app.state.settings.rate_limit_enabled = False
