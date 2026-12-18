from verify import verify


def replace(services, key):
    return verify(services.client, key.strip())
