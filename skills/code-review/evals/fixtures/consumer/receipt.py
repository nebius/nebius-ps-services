from library.api import quote


def receipt(amount):
    return quote(amount, "EUR")


if __name__ == "__main__":
    assert receipt(7) == "7 EUR"
