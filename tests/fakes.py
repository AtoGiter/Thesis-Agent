class FakeProvider:
    """Scripted stand-in for a model. Records every (system, user) call; repeats the last response."""

    def __init__(self, responses: list[str], remote: bool = False, model: str = "fake-model"):
        self.name = "fake"
        self.model = model
        self.remote = remote
        self._responses = list(responses)
        self.calls: list[tuple[str, str]] = []

    def complete_json(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        i = min(len(self.calls) - 1, len(self._responses) - 1)
        return self._responses[i]
