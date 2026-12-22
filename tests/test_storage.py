from heartwell.storage import CraftStore


def test_store_and_export(tmp_path):
    store = CraftStore(tmp_path / "crafts.db")
    craft_id = store.create_craft("2026-12-19T00:00:00+03:00", 1.0)
    store.add_decision(craft_id, 1, [{"name": "a"}], {"name": "a"}, "test")
    output = tmp_path / "crafts.csv"
    store.export_csv(output)
    assert "started_at" in output.read_text(encoding="utf-8-sig")
