"""Zahlen in deutscher Schreibweise für alle Texte, die Benutzer lesen."""


def num(x: float, digits: int = 2, sign: bool = False) -> str:
    text = f"{x:{'+' if sign else ''},.{digits}f}"
    return text.translate(str.maketrans(",.", ".,"))


def price(x: float) -> str:
    """Nachkommastellen nach Größenordnung, damit auch Kleinstkurse lesbar bleiben."""
    size = abs(x)
    return num(x, 2 if size >= 10 else 4 if size >= 0.1 else 6)


def units(x: float) -> str:
    return num(x, 6).rstrip("0").rstrip(",")
