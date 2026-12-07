"""Scroll text (digits . :) across the UNO Q's 8x13 LED matrix.

Python renders the frames and sends each one to the sketch (Bridge function
"matrix_frame", 104 chars of 0/1), so the sketch never blocks the IMU stream."""
import time

ROWS, COLS = 8, 13

# 5x7 digits; '.' and ':' are 2 columns wide
GLYPHS = {
    "0": ["01110", "10001", "10011", "10101", "11001", "10001", "01110"],
    "1": ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
    "2": ["01110", "10001", "00001", "00010", "00100", "01000", "11111"],
    "3": ["11110", "00001", "00001", "01110", "00001", "00001", "11110"],
    "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
    "5": ["11111", "10000", "11110", "00001", "00001", "10001", "01110"],
    "6": ["00110", "01000", "10000", "11110", "10001", "10001", "01110"],
    "7": ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
    "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
    "9": ["01110", "10001", "10001", "01111", "00001", "00010", "01100"],
    ".": ["00", "00", "00", "00", "00", "11", "11"],
    ":": ["00", "11", "11", "00", "11", "11", "00"],
}


def text_columns(text):
    """-> list of columns, each a list of ROWS 0/1 values, with 1 blank column between glyphs."""
    cols = []
    for ch in text:
        g = GLYPHS.get(ch)
        if g is None:
            continue
        for x in range(len(g[0])):
            cols.append([int(g[r][x]) if r < 7 else 0 for r in range(ROWS)])
        cols.append([0] * ROWS)
    return cols


def frames(text):
    """All scroll frames for one pass, as 104-char strings (row-major, 8 rows x 13 cols)."""
    blank = [[0] * ROWS] * COLS
    cols = blank + text_columns(text) + blank
    for off in range(len(cols) - COLS + 1):
        win = cols[off:off + COLS]
        yield "".join(str(win[c][r]) for r in range(ROWS) for c in range(COLS))


def scroll(send, text, passes=3, step_s=0.09):
    """send(frame_string) is called for every step; ends with a blank display."""
    for _ in range(passes):
        for f in frames(text):
            send(f)
            time.sleep(step_s)
    send("0" * (ROWS * COLS))
