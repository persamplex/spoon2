"""Device bookmarks and a single, explicit browser preview action."""
import asyncio
from contextlib import closing
import hashlib
import hmac
import json
from time import time
from urllib.parse import urlsplit

from browser_tabs import selected_target
from system_rules import configure, device_guard, settings
from site_rules import read_config, read_rules, test_selector, update_rules
from site_action_learning import learn_chat
from site_browser_actions import KINDS, run_on_tab, validate_selector, verify_chat


FASTPASS_EDITOR = "form [data-composer-input] .ProseMirror[contenteditable=true]"


def site_url(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 2048 or any(
        c.isspace() or not c.isprintable() or c == chr(92) for c in value
    ):
        raise ValueError("invalid_url")
    try:
        parts = urlsplit(value)
        if (parts.scheme in ("https", "http") and parts.hostname and
                parts.username is None and parts.port != 0):
            return value
    except ValueError:
        pass
    raise ValueError("invalid_url")


def action_context(db, data):
    identifier = data.get("id")
    url = site_url(data.get("url"))
    kind = data.get("kind")
    if kind not in KINDS:
        raise ValueError("invalid_action")
    if not isinstance(identifier, str) or not db.execute(
        "SELECT 1 FROM sites WHERE device_id = ? AND url = ?", (identifier, url)
    ).fetchone():
        raise ValueError("unknown_site")
    return identifier, url, kind


def configured_selector(db, fields, default=None):
    row = db.execute("SELECT selector FROM site_action_selectors WHERE device_id = ? AND url = ? AND kind = ?",
                     fields).fetchone()
    if row:
        selector = row["selector"]
        _, url, kind = fields
        # Older lessons captured the conversation label, which changes on a
        # project start page. Resolve it once for the panel, idle pool and API.
        if (kind == "input-box" and selector == r"div[aria-label=Ask\ ChatGPT]"
                and urlsplit(url).hostname == "chats-ai.fastpass-panel.ir"):
            return FASTPASS_EDITOR
        return selector
    if default is None:
        raise ValueError("selector_required")
    return default


def save_selector(db, fields, selector):
    db.execute("""INSERT INTO site_action_selectors VALUES (?, ?, ?, ?)
                  ON CONFLICT(device_id, url, kind) DO UPDATE SET selector = excluded.selector""",
               (*fields, selector))


def site_action(db, data):
    fields = action_context(db, data)
    if data["action"] == "site-action-save":
        source = data.get("source")
        if not isinstance(source, str) or len(source) > 16000:
            raise ValueError("invalid_source")
        try:
            source.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError("invalid_source") from None
        db.execute("""INSERT INTO site_actions VALUES (?, ?, ?, ?)
                      ON CONFLICT(device_id, url, kind) DO UPDATE SET source = excluded.source""",
                   (*fields, source))
        if "selector" in data:
            selector = data["selector"]
            if selector == "":
                db.execute("DELETE FROM site_action_selectors WHERE device_id = ? AND url = ? AND kind = ?", fields)
            else:
                save_selector(db, fields, validate_selector(selector))
            db.execute("DELETE FROM verified_site_actions WHERE device_id = ? AND url = ?", fields[:2])
        return {"saved": True}
    row = db.execute("SELECT source FROM site_actions WHERE device_id = ? AND url = ? AND kind = ?", fields).fetchone()
    selector = configured_selector(db, fields, "")
    return {"source": row["source"] if row else "", **({"selector": selector} if selector else {})}


async def manage_sites(registry, browsers, data):
    identifier = data.get("id")
    if not registry.secret(identifier):
        raise ValueError("unknown_device")
    action = data["action"]
    if action.startswith(("rule-", "error-")):
        with closing(registry.connect()) as db, db:
            site = action_context(db, {**data, "kind": KINDS[0]})[:2]
            if action in ("rule-list", "rule-system-save"):
                catalog = configure(db, site, data)
                return {**read_config(db, site), "system": catalog}
            if action != "rule-test":
                return update_rules(db, site, data)
        return await test_selector(connected_browser(browsers, identifier), site[1],
                                   validate_selector(data.get("selector")))
    if action == "site-test":
        browser = connected_browser(browsers, identifier)
        async with selected_target(browser, site_url(data.get("url")), True):
            return {"opened": True}
    with closing(registry.connect()) as db, db:
        if action in ("site-action-get", "site-action-save"):
            return site_action(db, data)
        if action == "site-save":
            url = site_url(data.get("url"))
            db.execute("INSERT OR IGNORE INTO sites VALUES (?, ?)", (identifier, url))
        rows = db.execute("SELECT url FROM sites WHERE device_id = ? ORDER BY rowid", (identifier,))
        return {"sites": [row[0] for row in rows]}


async def site_browser_action(registry, browsers, data, *, check):
    # Only a persisted website can be targeted. The selector draft is accepted for read-only checks.
    if registry is None:
        raise ValueError("enrollment_disabled")
    with closing(registry.connect()) as db:
        fields = action_context(db, data)
        rules = [] if check else read_rules(db, fields[:2])
        system = settings(db, fields[:2])
        answer_selector = configured_selector(db, (*fields[:2], "answer-box"), "") if fields[2] == "send-button" else ""
        selector = validate_selector(data.get("selector")) if check else configured_selector(db, fields)
    identifier, url, kind = fields
    message = data.get("message", "")
    if not isinstance(message, str) or len(message) > 4000 or (kind == "input-box" and not check and not message):
        raise ValueError("invalid_message")
    with device_guard(system):
        browser = connected_browser(browsers, identifier)
        result = await run_on_tab(browser, {
            "url": url, "kind": kind, "selector": selector, "check": check,
            "message": message if kind == "input-box" and not check else "",
        }, rules, system=system, answer_selector=answer_selector)
    if check:
        expires = int(time()) + 600
        result["proof"] = f"{expires}." + check_signature(registry, expires, fields, selector)
    return result


def check_signature(registry, expires, fields, selector):
    payload = json.dumps(["spoon2.site-check.v1", expires, *fields, selector]).encode()
    return hmac.new(registry.master_key, payload, hashlib.sha256).hexdigest()


def valid_proof(registry, proof, fields, selector):
    if not isinstance(proof, str) or not proof.isascii() or len(proof) > 85:
        return False
    expires, _, signature = proof.partition(".")
    return (expires.isdecimal() and int(expires) >= time() and
            hmac.compare_digest(signature, check_signature(registry, int(expires), fields, selector)))


def connected_browser(browsers, identifier, *, shared=False):
    browser = next((b for b in browsers if b.device.id == identifier), None)
    if browser is None:
        raise ValueError("offline")
    if not shared and browser.operator_lock.locked():
        raise ValueError("browser_busy")
    return browser


async def learn_site_flow(registry, browsers, data, on_ready=None):
    with closing(registry.connect()) as db:
        identifier, url, _ = action_context(db, {**data, "kind": KINDS[0]})
        rules = read_rules(db, (identifier, url))
        system = settings(db, (identifier, url))
    automatic = data.get("automatic") is True
    with device_guard(system):
        selectors = await learn_chat(connected_browser(browsers, identifier), url, on_ready,
                                     automatic=automatic, rules=rules, system=system)
    saved = set(selectors) == set(KINDS)
    verified = False
    if saved:
        with closing(registry.connect()) as db, db:
            action_context(db, {**data, "kind": KINDS[0]})
            previous = {kind: configured_selector(db, (identifier, url, kind), "") for kind in KINDS}
            if previous != selectors:
                db.execute("DELETE FROM verified_site_actions WHERE device_id = ? AND url = ?", (identifier, url))
                for kind, selector in selectors.items():
                    save_selector(db, (identifier, url, kind), selector)
            if automatic:
                db.execute("INSERT OR REPLACE INTO verified_site_actions VALUES (?, ?)", (identifier, url))
            verified = bool(db.execute("SELECT 1 FROM verified_site_actions WHERE device_id = ? AND url = ?",
                                       (identifier, url)).fetchone())
    expires = int(time()) + 600
    proofs = {kind: f"{expires}." + check_signature(registry, expires, (identifier, url, kind), selector)
              for kind, selector in selectors.items()}
    return {"selectors": selectors, "proofs": proofs, "saved": saved, "verified": verified}


async def site_flow(registry, browsers, data):
    if registry is None:
        raise ValueError("enrollment_disabled")
    with closing(registry.connect()) as db:
        identifier, url, _ = action_context(db, {**data, "kind": KINDS[0]})
        rules = read_rules(db, (identifier, url))
        system = settings(db, (identifier, url))
        if data["action"] == "site-flow-get":
            verified = db.execute("SELECT 1 FROM verified_site_actions WHERE device_id = ? AND url = ?",
                                  (identifier, url)).fetchone()
            return {"verified": bool(verified),
                    "selectors": {kind: configured_selector(db, (identifier, url, kind), "") for kind in KINDS}}
    drafts, proofs = data.get("selectors"), data.get("proofs")
    if not isinstance(drafts, dict) or not isinstance(proofs, dict):
        raise ValueError("checks_required")
    selectors = {kind: validate_selector(drafts.get(kind)) for kind in KINDS}
    if not all(valid_proof(registry, proofs.get(kind), (identifier, url, kind), selectors[kind]) for kind in KINDS):
        raise ValueError("checks_required")
    with device_guard(system):
        browser = connected_browser(browsers, identifier)
        with closing(registry.connect()) as db, db:
            db.execute("DELETE FROM verified_site_actions WHERE device_id = ? AND url = ?", (identifier, url))
        async with asyncio.timeout(50):
            await verify_chat(browser, url, selectors, rules=rules, system=system)
    with closing(registry.connect()) as db, db:
        action_context(db, {**data, "kind": KINDS[0]})
        for kind, selector in selectors.items():
            save_selector(db, (identifier, url, kind), selector)
        db.execute("INSERT OR REPLACE INTO verified_site_actions VALUES (?, ?)", (identifier, url))
    return {"verified": True}
