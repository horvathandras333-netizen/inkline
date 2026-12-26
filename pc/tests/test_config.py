import dataclasses

import pytest

import golden
from inkline import config


def test_the_phone_and_the_pc_start_with_the_same_line():
    shared = golden.load(golden.FIXTURES / "defaults.json")
    settings, _ = config.load(golden.FIXTURES / "no such file")
    ink, smoothing = settings.ink, settings.smoothing
    widths = [ink.max_width_small, ink.max_width_medium, ink.max_width_large]
    assert widths == shared.pop("max_widths")
    assert ink.min_width_ratio == shared.pop("min_width_ratio")
    assert ink.pressure_curve == shared.pop("pressure_curve")
    assert dataclasses.asdict(smoothing) == shared


def test_defaults_load_and_the_data_folder_can_move(monkeypatch, tmp_path):
    monkeypatch.setenv(config.DATA_DIR_VARIABLE, str(tmp_path))
    settings, warnings = config.load()
    assert warnings == []
    assert settings.ink.max_width_medium == 0.005
    config.save_setting("ink", "pressure_curve", 1.5)
    assert (tmp_path / "config.toml").is_file()
    assert config.load()[0].ink.pressure_curve == 1.5


def test_user_values_win_and_bad_ones_are_named(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        '[ink]\nmax_width_small = 0.02\nmin_width_ratio = 7\npressure_curve = "soft"\n'
        "max_width_large = true\nsparkle = 1\n[smoothing]\nbeta = 12\nmin_cutoff_hz = nan\n"
        "[colours]\nred = 1\n",
        encoding="utf-8",
    )
    defaults, _ = config.load(tmp_path / "missing.toml")
    settings, warnings = config.load(path)
    assert settings.ink.max_width_small == 0.02
    assert settings.smoothing.beta == 12.0
    assert settings.ink.min_width_ratio == defaults.ink.min_width_ratio
    assert settings.ink.pressure_curve == defaults.ink.pressure_curve
    assert settings.ink.max_width_large == defaults.ink.max_width_large
    assert settings.smoothing.min_cutoff_hz == defaults.smoothing.min_cutoff_hz
    named = ("min_width_ratio", "pressure_curve", "max_width_large", "sparkle", "min_cutoff_hz")
    assert len(warnings) == len(named) + 1
    for name in (*named, "[colours]"):
        assert any(name in warning for warning in warnings), name
    assert any("from 0 to 1, not 7. The default, 0.25, is used" in w for w in warnings)


def test_nobody_can_set_what_ends_every_connection(tmp_path):
    path = tmp_path / "config.toml"
    usual = config.load(tmp_path / "missing.toml")[0].connection
    for text, said in (
        ("port = 0", "port must be from 1 to 65535"),
        ("ping_every_s = 7", "ping_every_s must be from 0.05 to 2"),
        ("ping_every_s = 1.5\nsilence_s = 2", "silence_s must be at least twice"),
    ):
        path.write_text(f"[connection]\n{text}\n", encoding="utf-8")
        settings, [warning] = config.load(path)
        assert said in warning
        assert settings.connection == usual
    path.write_text("[connection]\nping_every_s = 0.5\nsilence_s = 2\n", encoding="utf-8")
    assert config.load(path)[1] == []


def test_saving_keeps_the_users_file_and_never_destroys_a_broken_one(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("# mine\n[ink]\nmax_width_small = 0.02 # thick\n", encoding="utf-8")
    config.save_setting("smoothing", "beta", 20.0, path)
    text = path.read_text(encoding="utf-8")
    assert "# mine" in text
    assert "max_width_small = 0.02 # thick" in text
    assert config.load(path)[0].smoothing.beta == 20.0
    with pytest.raises(config.ConfigError):
        config.save_setting("ink", "min_width_ratio", 2.0, path)

    path.write_text("[ink\nbroken", encoding="utf-8")
    settings, warnings = config.load(path)
    assert settings.smoothing.beta == 30.0
    assert "can't be read" in warnings[0]
    config.save_setting("smoothing", "beta", 25.0, path)
    assert config.load(path)[0].smoothing.beta == 25.0
    assert (tmp_path / "config.broken.toml").read_text(encoding="utf-8") == "[ink\nbroken"

    path.write_text("[also broken", encoding="utf-8")
    assert "keeps this one as config.broken2.toml" in config.load(path)[1][0]
    config.save_setting("smoothing", "beta", 26.0, path)
    assert (tmp_path / "config.broken.toml").read_text(encoding="utf-8") == "[ink\nbroken"
    assert (tmp_path / "config.broken2.toml").read_text(encoding="utf-8") == "[also broken"


def test_a_file_from_notepad_or_powershell_is_read(tmp_path):
    """Both can write a mark of three bytes at the beginning, which TOML doesn't know."""
    path = tmp_path / "config.toml"
    path.write_text("# mine\n[smoothing]\nbeta = 21.0\n", encoding="utf-8-sig")
    settings, warnings = config.load(path)
    assert (settings.smoothing.beta, warnings) == (21.0, [])
    config.save_setting("ghost", "seconds", 4.0, path)
    assert "# mine" in path.read_text(encoding="utf-8")
    assert config.load(path)[0].smoothing.beta == 21.0


@pytest.mark.parametrize(
    ("hotkey", "allowed"),
    [("Shift+A", False), ("Shift+shift+7", False), ("Shift+F5", True), ("Ctrl+Shift+A", True)],
)
def test_shift_alone_is_no_hotkey_for_a_letter(hotkey, allowed):
    assert (config.problem("hotkeys", "clear", hotkey) is None) is allowed
