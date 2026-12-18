"""Is the server's simc behind GitHub? What changed, and what matters for this character?"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone

REPO = "simulationcraft/simc"
BRANCH = "midnight"
COMPARE_URL = "https://api.github.com/repos/{repo}/compare/{base}...{head}"

CLASS_NAMES = {
    "deathknight": "Death Knight", "demonhunter": "Demon Hunter", "druid": "Druid", "evoker": "Evoker",
    "hunter": "Hunter", "mage": "Mage", "monk": "Monk", "paladin": "Paladin", "priest": "Priest",
    "rogue": "Rogue", "shaman": "Shaman", "warlock": "Warlock", "warrior": "Warrior",
}
SPECS = {
    "deathknight": ["Blood", "Frost", "Unholy"], "demonhunter": ["Havoc", "Vengeance", "Devourer"],
    "druid": ["Balance", "Feral", "Guardian", "Restoration"], "evoker": ["Devastation", "Preservation", "Augmentation"],
    "hunter": ["Beast Mastery", "Marksmanship", "Survival"], "mage": ["Arcane", "Fire", "Frost"],
    "monk": ["Brewmaster", "Mistweaver", "Windwalker"], "paladin": ["Holy", "Protection", "Retribution"],
    "priest": ["Discipline", "Holy", "Shadow"], "rogue": ["Assassination", "Outlaw", "Subtlety"],
    "shaman": ["Elemental", "Enhancement", "Restoration"], "warlock": ["Affliction", "Demonology", "Destruction"],
    "warrior": ["Arms", "Fury", "Protection"],
}
# Changes that affect every character: live game data (hotfixes) and item/effect data.
GENERAL_TAGS = {"live", "dbc", "items", "item", "trinket", "trinkets", "unique gear", "gear"}


class UpdateCheckError(RuntimeError):
    pass


def _tags(title: str) -> list[str]:
    return [t.strip().lower() for t in re.findall(r"\[([^\]]+)\]", title)]


def relevance(title: str, class_key: str | None) -> str:
    """'class' (your class/spec), 'general' (game data, items) or ''."""
    tags = _tags(title)
    if class_key:
        mine = {CLASS_NAMES.get(class_key, "").lower(), class_key.lower()}
        mine |= {s.lower() for s in SPECS.get(class_key, [])}
        if any(t in mine for t in tags):
            return "class"
    if any(t in ("test", "ptr", "beta") for t in tags):
        return ""                               # PTR/beta data doesn't change live sims
    if any(t in GENERAL_TAGS for t in tags) or "game data update" in title.lower():
        return "general"
    return ""


def fetch(base: str, head: str = BRANCH, timeout: float = 15) -> dict:
    """GitHub's compare API: commits in `head` that `base` doesn't have."""
    url = COMPARE_URL.format(repo=REPO, base=base, head=head)
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": "simforge-update-check"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 403 and "rate limit" in e.read().decode(errors="replace").lower():
            raise UpdateCheckError("GitHub's hourly limit for update checks was reached; try again later") from e
        if e.code == 404:
            raise UpdateCheckError(f"GitHub doesn't know commit {base[:7]}") from e
        raise UpdateCheckError(f"GitHub returned HTTP {e.code}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise UpdateCheckError(f"Couldn't reach GitHub: {getattr(e, 'reason', e)}") from e


def _date(s: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None
    except ValueError:
        return None


def summarize(data: dict, class_key: str | None) -> dict:
    """Turn a compare response into what the app shows."""
    commits = []
    for c in data.get("commits", []):
        msg = (c.get("commit") or {}).get("message") or ""
        title = msg.splitlines()[0] if msg else ""
        commits.append({
            "sha": c.get("sha", ""), "title": title, "url": c.get("html_url"),
            "date": ((c.get("commit") or {}).get("author") or {}).get("date"),
            "relevance": relevance(title, class_key),
        })
    commits.reverse()                           # newest first
    base_date = _date((((data.get("base_commit") or {}).get("commit") or {}).get("author") or {}).get("date"))
    age_days = (datetime.now(timezone.utc) - base_date).days if base_date else None
    return {
        "behind": int(data.get("ahead_by") or len(commits)),
        "commits": commits,
        "class_commits": sum(1 for c in commits if c["relevance"] == "class"),
        "general_commits": sum(1 for c in commits if c["relevance"] == "general"),
        "head": commits[0]["sha"] if commits else None,
        "base_date": base_date.isoformat() if base_date else None,
        "age_days": age_days,
    }


def check(base: str | None, class_key: str | None) -> dict:
    """Everything the app needs, or {'pinned': False} when the server isn't on a fixed commit."""
    if not base or not re.fullmatch(r"[0-9a-f]{7,40}", base):
        return {"pinned": False}
    return {"pinned": True, "base": base, **summarize(fetch(base), class_key)}


def describe(info: dict, class_label: str | None = None) -> str:
    """One line for the status bar."""
    if not info.get("pinned"):
        return "simc version unknown · Update to pin it"
    age = info.get("age_days")
    age_txt = "" if age is None else (" · today" if age < 1 else f" · {age} day{'s' if age != 1 else ''} old")
    if not info["behind"]:
        return f"simc {info['base'][:7]}{age_txt} · up to date"
    extra = []
    if info["class_commits"] and class_label:
        extra.append(f"{info['class_commits']} {class_label}")
    if info["general_commits"]:
        extra.append(f"{info['general_commits']} game data")
    more = f" ({', '.join(extra)})" if extra else ""
    return f"simc {info['base'][:7]}{age_txt} · {info['behind']} new commit{'s' if info['behind'] != 1 else ''}{more}"
