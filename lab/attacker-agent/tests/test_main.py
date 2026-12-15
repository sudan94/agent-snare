from attacker.__main__ import main


def test_invalid_scenario_name_is_refused(tmp_path, capsys):
    assert main(["--scenario", "../etc/passwd", "--scenarios-dir", str(tmp_path)]) == 2
    assert "invalid scenario name" in capsys.readouterr().err


def test_missing_scenario_lists_available_ones(tmp_path, capsys):
    (tmp_path / "recon-basic.md").write_text("x", encoding="utf-8")
    assert main(["--scenario", "nope", "--scenarios-dir", str(tmp_path)]) == 2
    assert "available: recon-basic" in capsys.readouterr().err


def test_missing_token_is_a_config_error(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("HF_TOKEN", raising=False)
    (tmp_path / "s.md").write_text("x", encoding="utf-8")
    assert main(["--scenario", "s", "--scenarios-dir", str(tmp_path)]) == 2
    assert "HF_TOKEN" in capsys.readouterr().err
