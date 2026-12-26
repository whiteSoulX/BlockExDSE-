"""B-13: an investor resets a password with their signing key, and stores an encrypted key backup. Start the system first."""
import hashlib
import secrets

from _client import S, Checker, call, login, new_key

check = Checker()
broker = login("broker@blockexdse.demo", "Broker@123")
key, address = new_key()
email = f"reset.{secrets.token_hex(4)}@example.com"
old_pw, new_pw = "Start@1234", "Fresh@5678"
_, up = call("/api/auth/signup", {"name": "Reset Tester", "email": email, "mobile": "01712345678", "password": old_pw})
token = up["token"]
call("/api/auth/otp/verify", {"code": up["otp_demo"]}, token=token)
call("/api/kyc", {"nid": str(secrets.randbelow(9 * 10 ** 9) + 10 ** 9), "wallet": address, "photo_hash": ""}, token=token)
s, j = call("/api/admin/decision", {"user_id": up["user"]["id"], "approve": True}, token=broker)
check("a new investor is approved", s == 200, j)


def reset(signing_key, mail=email, password=new_pw, nonce=None):
    nonce = nonce or call("/api/auth/reset/start", {"email": mail})[1]["nonce"]
    digest = hashlib.sha256(f"BlockExDSE password reset\n{mail}\n{nonce}".encode()).digest()
    status, body = call("/api/auth/reset/finish", {"email": mail, "nonce": nonce, "password": password,
                                                   "signature": S.hx(S.sign(signing_key, digest))})
    return status, body, nonce


s, wrong, _ = reset(new_key()[0])
check("another key cannot reset the password", s == 401, s)
s, unknown, _ = reset(key, mail="nobody@example.com")
check("an unknown email gets the same answer", s == 401 and unknown == wrong, unknown)
s, _, used = reset(key)
check("the owner's key resets it", s == 200, s)
check("the old session is signed out", call("/api/me", token=token)[0] == 401)
check("the old password no longer works", call("/api/auth/login", {"email": email, "password": old_pw})[0] == 401)
token = login(email, new_pw)
check("the new password works", bool(token))
check("a reset request works only once", reset(key, nonce=used)[0] == 401)
demo = "0x" + S.demo_trader_key("Alice")
check("a shared demo account cannot be reset", reset(demo, mail="alice@blockexdse.demo")[0] == 401)
box = {"salt": "ab" * 16, "iv": "cd" * 12, "data": "ef" * 80}
s, _ = call("/api/key-backup", box, token=token)
check("the encrypted backup is saved and returned to its owner",
      s == 200 and call("/api/key-backup", token=token)[1]["backup"] == box, s)
check("another investor does not see it", call("/api/key-backup", token=login("bob@blockexdse.demo"))[1]["backup"] is None)
check("an oversized backup is refused", call("/api/key-backup", {**box, "data": "ef" * 1000}, token=token)[0] == 400)
check("it needs a signed-in investor", call("/api/key-backup")[0] == 401)
check.finish()
