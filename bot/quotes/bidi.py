"""Right-to-left word order (Arabic, Urdu, Persian, Hebrew).

Each run is shaped by Pillow, but runs are placed left to right, so they are reordered here first.
This is a small version of the Unicode bidirectional algorithm, enough for chat messages."""
import unicodedata

MIRROR = str.maketrans('()[]{}<>«»', ')(][}{><»«')


def strong(text):
    """'R' or 'L' for the first strong character of text, else None."""
    for c in text:
        kind = unicodedata.bidirectional(c)
        if kind in ('R', 'AL'):
            return 'R'
        if kind == 'L':
            return 'L'
    return None


def visual(runs, base):
    """The runs of one line in left-to-right drawing order. base is the direction of the paragraph."""
    sides, last = [], base
    for kind, val, *_ in runs:
        side = strong(val) if kind == 't' else None
        if side:
            last = side
        elif kind == 't' and any(c.isdigit() for c in val):
            side = last   # a number stays beside the words before it
        sides.append(side)
    # Spaces, punctuation and emoji follow their neighbours when both agree, else the paragraph
    i = 0
    while i < len(sides):
        if sides[i]:
            i += 1
            continue
        j = i
        while j < len(sides) and not sides[j]:
            j += 1
        before = sides[i - 1] if i else base
        after = sides[j] if j < len(sides) else base
        sides[i:j] = [before if before == after else base] * (j - i)
        i = j
    groups = []
    for run, side in zip(runs, sides):
        run = list(run)
        if side == 'R' and run[0] == 't' and not strong(run[1]):
            if not any(c.isdigit() for c in run[1]):
                run[1] = run[1][::-1].translate(MIRROR)   # lone punctuation reads right to left too
        if not groups or groups[-1][0] != side:
            groups.append((side, []))
        groups[-1][1].append(run)
    if base == 'R':
        groups.reverse()
    return [run for side, part in groups for run in (part[::-1] if side == 'R' else part)]
