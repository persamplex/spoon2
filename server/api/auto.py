"""Process-local latency estimates and availability for the Auto alias."""
from dataclasses import dataclass
from time import monotonic

from api.memory import signature


@dataclass
class Sample:
    seconds: float = 6
    active: int = 0
    retry_at: float = 0
    updated: float = 0

    def finish(self, outcome, elapsed):
        self.active -= 1
        if outcome == "cancelled":
            return
        self.updated = monotonic()
        if outcome == "ok":
            self.seconds = .65 * self.seconds + .35 * elapsed
            self.retry_at = 0
        else:
            self.retry_at = self.updated + 45


_samples = {}


def sample(model, effort):
    key = model, effort.casefold() if effort else None
    now = monotonic()
    if len(_samples) >= 512:
        for old, item in list(_samples.items()):
            if not item.active and now - item.updated > 900:
                del _samples[old]
    return _samples.setdefault(key, Sample())


def detection_costs(db, available):
    """Use recent browser outcomes across restarts, including other models on the same site."""
    costs = {}
    for site, _, _ in available.values():
        if site in costs:
            continue
        rows = db.execute("""SELECT outcome FROM site_logs WHERE device_id=? AND url=?
            AND event IN ('api-chat','api-response','api-playground')
            AND outcome IN ('ok','no_reply','answer_incomplete','request_timeout')
            AND julianday(time) >= julianday('now','-24 hours') ORDER BY id DESC LIMIT 5""", site)
        history = [row[0] for row in rows]
        costs[site] = 4 if not history else (30 if history[0] != "ok" else 0)
    return costs


def choose(available, browsers, effort, scope_for, history, prefs):
    if not available:
        raise ValueError("model_not_found")
    online = {browser.device.id: browser for browser in browsers}
    candidates = []
    now = monotonic()
    supported = False
    prefixes = {}
    for model, (site, models, levels) in available.items():
        if effort is not None and (not isinstance(effort, str) or effort.casefold() not in levels):
            continue
        supported = True
        browser = online.get(site[0])
        if browser is None:
            continue
        item = sample(model, effort)
        pool = browser.api_pool
        warm = False
        if prefs["memory"] and browser.conversations:
            scope = scope_for(model)
            for target, (owner, length, prefix, _) in browser.conversations.items():
                used = browser.api_used.get(target)
                if owner != scope or length >= len(history) or not used:
                    continue
                if prefs["keep_alive"] and now - used[1] >= prefs["keep_seconds"]:
                    continue
                if length not in prefixes:
                    prefixes[length] = signature(history[:length])
                if prefixes[length] == prefix:
                    warm = True
                    break
        blocked = pool.slots.locked() or (not pool.active and browser.operator_lock.locked())
        estimate = item.seconds if now - item.updated < 900 else 6
        score = estimate + 2 * item.active + pool.active - (5 if warm else 0)
        score += prefs.get("detection_costs", {}).get(site, 0)
        candidates.append((item.retry_at > now, blocked, score, model))
    if not candidates:
        raise ValueError("offline" if supported else "unsupported_effort")
    return min(candidates)[-1]
