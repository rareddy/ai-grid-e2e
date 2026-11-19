"""Read a secret at the terminal, echoing one '*' per character typed.

The value itself is never echoed, logged or returned anywhere but the caller.
Without a controlling terminal (or on platforms without termios) this falls back
to ``getpass``, which echoes nothing.
"""

import getpass
import os
import sys
from collections.abc import Callable

BACKSPACE = (0x7F, 0x08)
ENTER = (0x0A, 0x0D)
CTRL_D, CTRL_U, ESCAPE = 0x04, 0x15, 0x1B


def masked_bytes(read: Callable[[], bytes], write: Callable[[str], None]) -> str:
    """Collect bytes until Enter, echoing '*' per character and handling editing keys.

    Backspace removes the last character, Ctrl-U clears the input, Ctrl-D on empty
    input ends it as EOF, and escape sequences (arrow keys) are ignored. Multi-byte
    UTF-8 characters count as one character.
    """
    value = bytearray()
    escape = False
    while True:
        byte = read()
        if not byte:
            raise EOFError
        code = byte[0]
        if escape:
            # CSI sequences end with a byte in 0x40-0x7E; the '[' introducer continues.
            if code != ord("[") and 0x40 <= code <= 0x7E:
                escape = False
            continue
        if code in ENTER:
            write("\n")
            return value.decode("utf-8", errors="strict")
        if code == ESCAPE:
            escape = True
        elif code in BACKSPACE:
            if value:
                while value and value[-1] & 0xC0 == 0x80:
                    value.pop()
                value.pop()
                write("\b \b")
        elif code == CTRL_U:
            write("\b \b" * count_characters(value))
            value.clear()
        elif code == CTRL_D:
            if not value:
                raise EOFError
        elif code >= 0x20:
            value.append(code)
            if code & 0xC0 != 0x80:  # Lead byte of a character, not a continuation.
                write("*")


def count_characters(value: bytes | bytearray) -> int:
    return sum(1 for byte in value if byte & 0xC0 != 0x80)


def stdin_is_terminal() -> bool:
    """The real standard-input descriptor, not a replaced or captured stream object."""
    try:
        return os.isatty(sys.stdin.fileno())
    except (AttributeError, OSError, ValueError):
        return False


def read_secret(prompt: str) -> str:
    """Prompt on the terminal and return the secret typed, masking it with '*'."""
    if not stdin_is_terminal():
        return getpass.getpass(prompt)
    try:
        import termios
        import tty
    except ImportError:
        return getpass.getpass(prompt)
    try:
        terminal = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
    except OSError:
        return getpass.getpass(prompt)
    try:
        previous = termios.tcgetattr(terminal)
    except termios.error:
        os.close(terminal)
        return getpass.getpass(prompt)

    def write(text: str) -> None:
        os.write(terminal, text.encode())

    try:
        write(prompt)
        # cbreak: no echo, no line buffering; Ctrl-C still raises KeyboardInterrupt.
        tty.setcbreak(terminal, termios.TCSANOW)
        return masked_bytes(lambda: os.read(terminal, 1), write)
    except UnicodeDecodeError:
        write("\n")
        raise ValueError("The secret was not valid UTF-8 text.") from None
    except KeyboardInterrupt:
        write("\n")
        raise
    finally:
        termios.tcsetattr(terminal, termios.TCSADRAIN, previous)
        os.close(terminal)
