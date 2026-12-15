"""Translate a site's recorded menu labels into stable reasoning effort levels."""
import json

ALIASES = {
    "low": ("low", "fast", "instant", "quick", "light", "سریع", "کم"),
    "medium": ("medium", "balanced", "normal", "standard", "متوسط"),
    "high": ("high", "hard", "deep", "thinking", "extended", "زیاد"),
}


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS thinking_map(
        device_id TEXT NOT NULL, url TEXT NOT NULL, level TEXT NOT NULL,
        name TEXT NOT NULL COLLATE NOCASE, PRIMARY KEY(device_id,url,level),
        FOREIGN KEY(device_id,url) REFERENCES sites(device_id,url) ON DELETE CASCADE)""")


def mapping(db, site, names):
    choices = {name.casefold(): name for name in names}
    result = {}
    for level, aliases in ALIASES.items():
        for alias in aliases:
            if alias in choices:
                result[level] = choices[alias]
                break
    for level, name in db.execute("SELECT level,name FROM thinking_map WHERE device_id=? AND url=?", site):
        if name in names:
            result[level] = name
    return {level: result[level] for level in ALIASES if level in result}


def assign(db, site, data, names):
    level, name = data.get("level"), data.get("name")
    if not isinstance(level,str) or level not in ALIASES or (name is not None and name not in names):
        raise ValueError("invalid_mapping")
    db.execute("DELETE FROM thinking_map WHERE device_id=? AND url=? AND level=?", (*site,level))
    if name is not None:
        db.execute("INSERT INTO thinking_map VALUES (?,?,?,?)", (*site,level,name))


def paths(db, site):
    saved = {name: json.loads(steps) for name,steps in db.execute(
        "SELECT name,steps FROM site_choices WHERE device_id=? AND url=? AND kind='thinking'",site)}
    levels = mapping(db,site,saved)
    # Keep old clients using a site's original label working.
    routes = {name.casefold(): steps for name,steps in saved.items()}
    routes.update({level:saved[name] for level,name in levels.items()})
    return routes, levels
