class FakePusher:
    def __init__(self, invalid: list[str] | None = None):
        self.sent: list[tuple[list[str], dict[str, str]]] = []
        self.data: list[tuple[list[str], dict[str, str]]] = []
        self.invalid = invalid or []

    async def send_incoming_call(self, tokens, payload):
        self.sent.append((list(tokens), dict(payload)))
        return [t for t in tokens if t in self.invalid]

    async def send_data(self, tokens, payload):
        self.data.append((list(tokens), dict(payload)))
        return [t for t in tokens if t in self.invalid]
