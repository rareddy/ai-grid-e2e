"""Masked password entry: one '*' per character, editing keys, getpass fallback."""

import pytest

from ai_grid_e2e import secret_prompt
from ai_grid_e2e.secret_prompt import masked_bytes


def run(typed: bytes) -> tuple[str, str]:
    stream = iter(typed[i : i + 1] for i in range(len(typed)))
    shown: list[str] = []
    value = masked_bytes(lambda: next(stream, b""), shown.append)
    return value, "".join(shown)


def test_each_character_shows_one_star_and_never_the_value():
    value, shown = run(b"s3cret\r")
    assert value == "s3cret"
    assert shown == "******\n"


def test_backspace_and_ctrl_u_edit_the_input():
    value, shown = run(b"abX\x7fc\r")
    assert value == "abc" and shown == "***\b \b*\n"
    value, shown = run(b"wrong\x15ok\n")
    assert value == "ok" and shown == "*****" + "\b \b" * 5 + "**\n"
    value, _ = run(b"\x7f\x7fa\r")  # Backspace on empty input does nothing.
    assert value == "a"


def test_multibyte_characters_and_arrow_keys():
    value, shown = run("pä€".encode() + b"\x1b[D\x1b[A" + b"\x7f!\r")
    assert value == "pä!"
    assert shown == "***\b \b*\n"


def test_ctrl_d_or_end_of_input_on_empty_value_is_eof():
    with pytest.raises(EOFError):
        run(b"\x04")
    with pytest.raises(EOFError):
        run(b"abc")


def test_without_a_terminal_falls_back_to_getpass(monkeypatch):
    monkeypatch.setattr(secret_prompt, "stdin_is_terminal", lambda: False)
    monkeypatch.setattr("getpass.getpass", lambda prompt: "from-getpass:" + prompt)
    assert secret_prompt.read_secret("Password: ") == "from-getpass:Password: "


@pytest.mark.skipif(not hasattr(__import__("os"), "fork"), reason="needs a POSIX pseudo-terminal")
def test_real_terminal_shows_stars_and_restores_echo():
    import os
    import pty
    import select
    import sys

    pid, master = pty.fork()
    if pid == 0:  # Child: its controlling terminal is the pseudo-terminal.
        try:
            import termios

            from ai_grid_e2e.secret_prompt import read_secret

            sys.stdin = open(0)  # pytest replaced the stream objects; use the real terminal.
            value = read_secret("Password: ")
            echo = bool(termios.tcgetattr(0)[3] & termios.ECHO)
            os.write(1, f"[{value}|echo={echo}]\n".encode())
        finally:
            os._exit(0)
    output = b""

    def read_until(marker: bytes) -> None:
        nonlocal output
        while marker not in output:
            ready, _, _ = select.select([master], [], [], 10)
            assert ready, output
            output += os.read(master, 1024)

    read_until(b"Password: ")
    os.write(master, b"ab\x7fcd\r")
    read_until(b"]")
    os.waitpid(pid, 0)
    os.close(master)
    text = output.decode()
    assert "Password: **\b \b**" in text
    assert "[acd|echo=True]" in text
    assert "acd" not in text.split("[acd")[0]  # The value itself never appeared.
