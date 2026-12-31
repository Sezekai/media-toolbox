"""The 2.13 look: everyone moves to it once, keeping the look they had; every tool belongs to one group."""
import fileops
import appearance
import tool_groups


def test_old_default_moves_to_new_look(tmp_path, monkeypatch):
    store = tmp_path / "appearance.json"
    monkeypatch.setattr(appearance, "_store_file", lambda: store)
    fileops.write_json(store, {"current": appearance.PREVIOUS_THEME, "active": "Default",
                               "saved": [appearance.CLASSIC_THEME]})
    data = appearance.load_store()
    assert appearance.same_look(data["current"], appearance.DEFAULT_THEME)
    assert data["look"] == appearance.LOOK and data["active"] == "Default"
    assert any(appearance.same_look(t, appearance.PREVIOUS_THEME) for t in data["saved"])
    assert any(appearance.same_look(t, appearance.CLASSIC_THEME) for t in data["saved"])
    again = appearance.load_store()          # only once: choosing another look afterwards sticks
    assert len(again["saved"]) == len(data["saved"])


def test_own_look_is_kept_as_a_theme(tmp_path, monkeypatch):
    store = tmp_path / "appearance.json"
    monkeypatch.setattr(appearance, "_store_file", lambda: store)
    mine = {**appearance.PREVIOUS_THEME, "name": "Mine", "accent": {"stops": ["#ff7ab6"], "angle": 90}}
    fileops.write_json(store, {"current": mine, "active": "Mine", "saved": []})
    data = appearance.load_store()
    assert appearance.same_look(data["current"], appearance.DEFAULT_THEME)
    kept = [t for t in data["saved"] if t["name"] == "My look before 2.13"]
    assert kept and kept[0]["accent"]["stops"] == ["#ff7ab6"]
    # a look chosen after the move isn't undone on the next start
    data["current"] = appearance.normalize(mine)
    appearance.save_store(data)
    assert appearance.load_store()["current"]["accent"]["stops"] == ["#ff7ab6"]


def test_every_tool_is_in_one_group():
    import main
    keys = [k for k, *_ in main.TOOLS if k != "home"]
    grouped = [k for g in tool_groups.GROUPS for k in g[4]]
    assert sorted(keys) == sorted(grouped) and len(grouped) == len(set(grouped))
    assert tool_groups.colour_of("silent") == "#ff9f4a" and tool_groups.colour_of("home") == tool_groups.GENERAL
    assert tool_groups.group_id("group:pictures") == "pictures" and tool_groups.group_id("settings") == "general"
