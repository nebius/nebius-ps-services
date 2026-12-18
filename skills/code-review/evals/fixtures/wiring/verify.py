"""The local client stands in for the remote transport."""


class Client:
    def ready(self, key):
        return key == "candidate"


class Services:
    def __init__(self):
        self.client = Client()


def verify(services, key):
    return services.client.ready(key)
