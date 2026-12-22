def total(items):
    if any(price < 0 or count < 0 for price, count in items):
        raise ValueError("negative price or quantity")
    return sum(price * count for price, count in items)
