"""Fan DY1235 RF protocol — build OMG Pilight raw strings per button.

Frame (41 bit, OOK 433.92): [1-24 ID][25-30 CMD][31-32 ctr][33-38 CMD^001111][39-40 ~ctr][41 0]
sync +7377-1078, bit1=+730-330, bit0=+340-720.

See ../docs/protocol.md for how this was reverse-engineered.
"""
ID = "011100100100000000001101"

CMD = {
    "Speed1": "010000", "Speed2": "101011", "Speed3": "100111",
    "Speed4": "001000", "Speed5": "100000", "Speed6": "100011",
    "FanOFF": "000100", "LightON": "011111", "LightOFF": "101111",
    "WW": "011011", "NW": "011001", "DW": "100001",
    "FwdRev": "010100", "Sleep": "001100", "Bright+": "011100", "Bright-": "001010",
    "Timer1H": "000111", "Timer3H": "000110", "Timer6H": "000101",
}


def _xor(a, b):
    return "".join("1" if x != y else "0" for x, y in zip(a, b))


def build_frame(button, ctr):
    """Return 41-bit frame string for button at counter value ctr (0-3)."""
    x = CMD[button]
    cc = format(ctr & 3, "02b")
    ncc = "".join("1" if c == "0" else "0" for c in cc)
    frame = ID + x + cc + _xor(x, "001111") + ncc + "0"
    assert len(frame) == 41, len(frame)
    return frame


def pilight_raw(button, ctr, repeats=8):
    """Return OMG Pilight raw payload string c:..;p:..;r:..@ for one frame."""
    frame = build_frame(button, ctr)
    c = "01" + "".join("23" if b == "1" else "32" for b in frame)
    return f"c:{c};p:7377,1078,725,340;r:{repeats}@"
