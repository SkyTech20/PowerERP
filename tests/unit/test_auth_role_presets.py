"""The role presets of decision 0041 §12.2 for the CRM and the quotes (wave 7 task D), and the labels the roles screen
shows for every screen and action of the catalog (Administration > Roles, EN and FR)."""

from __future__ import annotations

import re
from pathlib import Path

from powererp.core import permissions as P
from powererp.modules.auth import roles

STATIC = Path(__file__).resolve().parents[2] / "static"


def _presets() -> dict[str, set[str]]:
    return {p["cPreset"]: set(p["permissions"]) for p in roles.presets()}


def test_the_manager_approves_quotes_a_rep_does_not():
    by = _presets()
    rep, manager, finance = by["rep"], by["manager"], by["finance"]
    actions = P.SCREEN_BY_KEY["sales.quotes"].actions
    assert {"view", "approve", "send", "accept"} <= set(actions)  # decision 0041 §12 (W3)
    assert "convert" in actions  # 0041 §12.2: the rep converts (the route comes with the orders, W4)
    for perm in ("view", "create", "edit", "send", "accept", "print", "convert"):  # submit and revise are "edit"
        assert f"sales.quotes:{perm}" in rep, perm
    assert "sales.quotes:delete" not in rep  # not in the §12.2 matrix
    assert "sales.quotes:approve" not in rep and "sales.quotes:reprice" not in rep
    assert {f"sales.quotes:{a}" for a in actions} <= manager  # every action of the quotes, approve included
    assert "sales.quotes:view" in finance and "sales.quotes:edit" not in finance
    assert not any(p.startswith("sales.quotes") for p in by["marketing"])
    assert "sales.quotes:approve" in by["owner"]


def test_the_crm_of_the_presets():
    by = _presets()
    rep, manager = by["rep"], by["manager"]
    # a rep works its own pipeline and follow-ups (the record scope keeps it to its own), no merge, no import
    assert {"crm.pipeline:view", "crm.pipeline:create", "crm.pipeline:edit", "crm.pipeline:close"} <= rep
    assert "crm.activities:edit" in rep and "crm.pipeline:delete" not in rep
    assert not any(p.startswith(("crm.import", "crm.duplicates", "crm.report")) for p in rep)
    assert "crm.pipeline:edit_shared_views" not in rep
    # a manager: + closing its team's, shared views, import, duplicates and merge, the owner report
    assert {
        "crm.pipeline:close",
        "crm.pipeline:edit_shared_views",
        "crm.duplicates:merge",
        "crm.report:view",
    } <= manager
    assert "crm.pipeline:delete" not in manager
    assert [p["cRecordScope"] for p in roles.presets()] == ["own", "team", "all", "all", "all"]


def _i18n_keys() -> dict[str, set[str]]:
    """The keys of static/i18n*.js per language (Object.assign(I.<lang>, {...}) blocks, and i18n.js' <lang>: {...})."""
    keys: dict[str, set[str]] = {"fr": set(), "en": set()}
    marker = re.compile(r"Object\.assign\(I\.(fr|en)|^\s{2}(fr|en): \{", re.M)
    for f in STATIC.glob("i18n*.js"):
        src = f.read_text(encoding="utf-8")
        marks = list(marker.finditer(src))
        for i, m in enumerate(marks):
            end = marks[i + 1].start() if i + 1 < len(marks) else len(src)
            keys[m.group(1) or m.group(2)] |= set(re.findall(r'^\s+"([^"]+)":', src[m.end() : end], re.M))
    return keys


def test_every_screen_and_action_of_the_roles_screen_has_its_label_in_both_languages():
    keys = _i18n_keys()
    assert len(keys["fr"]) > 1000 and len(keys["en"]) > 1000
    missing = [
        (lang, key)
        for s in P.SCREENS
        for key in (f"menu.{s.key}", f"menu.{s.module}", *(f"rl.act.{a}" for a in s.actions))
        for lang in ("fr", "en")
        if key not in keys[lang]
    ]
    assert missing == []
