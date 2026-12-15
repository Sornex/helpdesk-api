from helpdesk.cli import main


def test_create_user_prints_key_once(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HELPDESK_DATABASE_URL", f"sqlite:///{tmp_path / 'cli.db'}")
    assert main(["create-user", "Anna Agent", "agent"]) == 0
    out = capsys.readouterr().out
    assert "created agent #1 Anna Agent" in out
    assert "API key (shown once): hd_" in out
