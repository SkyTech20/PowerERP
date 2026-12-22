"""The UI files: the page loads the ES modules, served with a JavaScript type, and every import resolves."""

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "static"


def test_index_loads_the_entry_module(client):
    html = client.get("/").get_data(as_text=True)
    assert '<script type="module" src="assets/js/main.js"></script>' in html


def test_modules_are_served_as_javascript(client):
    for path in sorted((STATIC / "js").rglob("*.js")):
        res = client.get("/assets/" + path.relative_to(STATIC).as_posix())
        assert res.status_code == 200, path
        assert res.mimetype == "text/javascript", path  # browsers refuse modules sent as text/plain


def test_brand_files_are_served_with_their_type(client):
    # the browser ignores a manifest or a font sent with the wrong type; the page links them all
    html = client.get("/").get_data(as_text=True)
    expected = {
        "brand/favicon.svg": "image/svg+xml",
        "brand/logo-on-dark.svg": "image/svg+xml",
        "brand/icon.svg": "image/svg+xml",
        "brand/manifest.webmanifest": "application/manifest+json",
        "brand/fonts/InterVariable.woff2": "font/woff2",
        "brand/apple-touch-icon.png": "image/png",
    }
    for path, mimetype in expected.items():
        res = client.get("/assets/" + path)
        assert res.status_code == 200, path
        assert res.mimetype == mimetype, path
    for path in ("brand/favicon.svg", "brand/favicon.ico", "brand/manifest.webmanifest", "brand/apple-touch-icon.png"):
        assert f'"assets/{path}"' in html, path


def test_favicon_at_the_root_is_served_before_login(anon):
    # browsers ask for /favicon.ico on their own, also on the login screen: no 401 in the console
    res = anon.get("/favicon.ico")
    assert res.status_code == 200
    assert res.mimetype == "image/x-icon"
    assert res.data == (STATIC / "brand" / "favicon.ico").read_bytes()
    assert anon.get("/api/summary").status_code == 401  # only the icon is open, not the data


def test_every_import_points_to_an_existing_export():
    files = {p: p.read_text(encoding="utf-8") for p in (STATIC / "js").rglob("*.js")}
    exports = {
        p: set(re.findall(r"^export (?:async )?(?:function|const|let) ([\w$]+)", text, re.M))
        for p, text in files.items()
    }
    for path, text in files.items():
        for names, target in re.findall(r'^import \{ ([^}]+) \} from "([^"]+)";', text, re.M):
            module = (path.parent / target).resolve()
            assert module in exports, (path.name, target)
            # "icon as svg": the name exported is the one before "as"
            missing = {n.split(" as ")[0].strip() for n in names.split(",")} - exports[module]
            assert not missing, (path.name, target, missing)


def _messages():
    """The keys of the English and French texts, from every translation file (English or French block first)."""
    keys = {"en": set(), "fr": set()}
    for path in sorted(STATIC.glob("i18n*.js")):
        text = path.read_text(encoding="utf-8")
        fr = re.search(r"^\s*(?:Object\.assign\(I\.fr, \{|fr: \{)", text, re.M)
        en = re.search(r"^\s*(?:Object\.assign\(I\.en, \{|en: \{)", text, re.M)
        assert fr, path.name
        first, second = ("fr", "en") if en and fr.start() < en.start() else ("en", "fr")
        cut = (en if first == "fr" else fr).start()
        keys[first] |= set(re.findall(r'^\s*"([\w.-]+)":', text[:cut], re.M))
        keys[second] |= set(re.findall(r'^\s*"([\w.-]+)":', text[cut:], re.M))
    return keys


def test_every_server_error_has_a_message_in_both_languages():
    # without one, the user only sees "Something went wrong" and cannot tell which field to fix
    root = STATIC.parent / "powererp"
    codes = set()
    for path in root.rglob("*.py"):
        codes |= set(re.findall(r'AppError\(\s*"([a-z0-9_]+)"', path.read_text(encoding="utf-8")))
    assert len(codes) > 40
    keys = _messages()
    for lang in ("en", "fr"):
        missing = sorted(c for c in codes if "err." + c not in keys[lang])
        assert not missing, (lang, missing)


def test_the_files_are_served_by_assets_only(anon, admin):
    # Flask's own /static/<path> served the same files behind the login (S5 of the API audit): removed
    res = anon.get("/assets/js/main.js")
    assert res.status_code == 200 and res.mimetype == "text/javascript"  # open: the login screen needs it
    assert anon.get("/assets/js/nope.js").status_code == 404
    assert admin.get("/static/js/main.js").status_code == 404
    assert "static" not in {r.endpoint for r in admin.application.url_map.iter_rules()}
