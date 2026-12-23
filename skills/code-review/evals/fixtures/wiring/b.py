from verify import verify


def replace(services, key):
    return verify(services, key.strip())
