# names.py - fit student names on a 16-character OLED line.

def initials(other_names, limit=None):
    letters = [w[0].upper() for w in other_names.replace("-", " ").split() if w]
    if limit is not None:
        letters = letters[:limit]
    return ".".join(letters) + "." if letters else ""


def short_name(surname, other_names, width=16):
    """'Adeyemi', 'Tolu Olamide' -> 'ADEYEMI T.O.'
    Drops extra initials, then shortens the surname, so it always fits."""
    sur = surname.strip().upper()
    count = len([w for w in other_names.replace("-", " ").split() if w])
    for limit in range(count, 0, -1):
        ini = initials(other_names, limit)
        if len(sur) + 1 + len(ini) <= width:
            return sur + " " + ini
        if limit <= 2:
            break
    ini = initials(other_names, 2)
    if not ini:
        return sur[:width]
    return sur[:width - len(ini) - 1] + " " + ini
