"""The full dataset (a client's real data) is not in the repository nor in the images: without its files the
ERP seeds the fictitious data of data/demo (docs/decisions/0015)."""

from pathlib import Path

from powererp.seed import demo
from powererp.seed.demo import FULL_DATASET_FILES, DemoData, full_dataset_available


def test_full_dataset_needs_every_file(tmp_path: Path) -> None:
    assert not full_dataset_available(tmp_path)
    for name in FULL_DATASET_FILES[:-1]:
        (tmp_path / name).write_text("[]", encoding="utf-8")
    assert not full_dataset_available(tmp_path)  # one file missing: no full dataset
    (tmp_path / FULL_DATASET_FILES[-1]).write_text("[]", encoding="utf-8")
    assert full_dataset_available(tmp_path)


def test_without_the_real_files_the_default_dataset_is_the_demo(monkeypatch) -> None:
    monkeypatch.setattr(demo, "full_dataset_available", lambda root=None: False)
    for dataset in ("", "default", "full"):
        data = DemoData.load(dataset, "purchasing")
        assert data.folder.name == "demo"
        assert data.name == DemoData.load("demo", "purchasing").name
        assert data.lists["seed_invoices"] == DemoData.load("demo", "purchasing").lists["seed_invoices"]
        # the fictitious suppliers of data/demo, never the full list
        codes = {s["cCode"] for s in data.lists["supplier_terms_data"]}
        assert "TECBUR" in codes
    maple = DemoData.load("", "maple")
    assert maple.lists["gl_ttGL_data"] == DemoData.load("demo", "maple").lists["gl_ttGL_data"]


def test_the_demo_dataset_never_reads_the_real_files(monkeypatch) -> None:
    def refuse(root=None):
        raise AssertionError("ERP_DATASET=demo must not look for the full dataset")

    monkeypatch.setattr(demo, "full_dataset_available", refuse)
    assert DemoData.load("demo", "maple").folder.name == "demo"
