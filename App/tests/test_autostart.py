import plistlib

from copilot_led import autostart


def test_macos_launch_agent(tmp_path):
    autostart.enable("darwin", tmp_path, "/usr/local/bin/python3")
    plist = tmp_path / "Library" / "LaunchAgents" / f"{autostart.LABEL}.plist"
    assert plistlib.loads(plist.read_bytes())["ProgramArguments"] == [
        "/usr/local/bin/python3", "-m", "copilot_led"]
    assert autostart.is_enabled("darwin", tmp_path)
    autostart.disable("darwin", tmp_path)
    assert not autostart.is_enabled("darwin", tmp_path)


def test_linux_desktop_entry_quotes_paths(tmp_path):
    autostart.enable("linux", tmp_path, "/opt/my apps/python3")
    entry = (tmp_path / ".config" / "autostart" / "copilot-led.desktop").read_text()
    assert 'Exec="/opt/my apps/python3" -m copilot_led\n' in entry
    assert autostart.is_enabled("linux", tmp_path)


def test_turning_autostart_on_or_off_removes_the_entry_of_the_old_name(tmp_path):
    # The app was called copilot-status-led before.
    old = [tmp_path / ".config" / "autostart" / "copilot-status-led.desktop",
           tmp_path / "Library" / "LaunchAgents" / "io.github.alekseigolikov.copilot-status-led.plist"]
    for path in old:
        path.parent.mkdir(parents=True)
        path.write_text("old")
    autostart.enable("linux", tmp_path, "/usr/bin/python3")
    autostart.disable("darwin", tmp_path)
    assert not any(path.exists() for path in old)
