from unittest.mock import Mock

from thesis_agent.assistant.conversation import ConversationRegistry
from thesis_agent.voice.session import AgentReply, PendingAction, VoiceSession

ACTION = PendingAction("start extraction", {"x": 1})


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def factory_for(execute=None):
    execute = execute or Mock(return_value="Done.")
    return lambda: VoiceSession(None, None, Mock(return_value=AgentReply("Sure.", ACTION)), execute)


def test_new_conversation_gets_random_id():
    reg = ConversationRegistry()
    a, _ = reg.get_or_create(None, factory_for())
    b, _ = reg.get_or_create(None, factory_for())
    assert a != b
    for i in (a, b):
        assert len(i) == 16 and int(i, 16) >= 0


def test_same_id_returns_same_session():
    reg = ConversationRegistry()
    cid, s = reg.get_or_create(None, factory_for())
    cid2, s2 = reg.get_or_create(cid, factory_for())
    assert cid2 == cid and s2 is s


def test_unknown_id_creates_a_new_conversation():
    reg = ConversationRegistry()
    cid, s = reg.get_or_create("deadbeefdeadbeef", factory_for())
    assert cid != "deadbeefdeadbeef" and s is not None


def test_expired_conversation_is_dropped_with_its_pending_action():
    clock, execute = Clock(), Mock(return_value="Done.")
    reg = ConversationRegistry(ttl_s=100, clock=clock)
    cid, s = reg.get_or_create(None, factory_for(execute))
    s.handle_text("start", "en")
    assert s.pending == ACTION
    clock.t = 101
    cid2, s2 = reg.get_or_create(cid, factory_for(execute))
    assert cid2 != cid and s2 is not s and s2.pending is None
    s2.handle_text("yes", "en")
    execute.assert_not_called()


def test_sweep_removes_only_expired():
    clock = Clock()
    reg = ConversationRegistry(ttl_s=100, clock=clock)
    old, _ = reg.get_or_create(None, factory_for())
    clock.t = 80
    new, s_new = reg.get_or_create(None, factory_for())
    clock.t = 120
    reg.sweep()
    assert reg.get_or_create(new, factory_for())[1] is s_new
    assert reg.get_or_create(old, factory_for())[0] != old


def test_drop_forgets_the_conversation():
    reg = ConversationRegistry()
    cid, s = reg.get_or_create(None, factory_for())
    reg.drop(cid)
    reg.drop(cid)
    assert reg.get_or_create(cid, factory_for())[1] is not s
