from app.quant.text import num, price, units


def test_german_numbers() -> None:
    assert num(1234567.891) == "1.234.567,89"
    assert num(-0.5, 1, sign=True) == "-0,5"
    assert num(3, sign=True) == "+3,00"
    assert price(72090.767) == "72.090,77"
    assert price(1.08456) == "1,0846"
    assert price(0.00001234) == "0,000012"
    assert units(5) == "5"
    assert units(0.125) == "0,125"
    assert units(1500) == "1.500"
