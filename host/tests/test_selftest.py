from dhoop_host.cli import main


def test_headless_selftest_passes(tmp_path, capsys):
    assert main(["--selftest", "--selftest-seconds", "2", "--out", str(tmp_path)]) == 0
    assert "Self-test PASSED" in capsys.readouterr().out
