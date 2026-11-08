import pytest

from tests.fakes import FakeProvider
from thesis_agent.config import Settings
from thesis_agent.fields import ConfigError
from thesis_agent.providers import registry
from thesis_agent.providers.ollama import OllamaProvider


@pytest.fixture
def clean_registry():
    before = dict(registry._FACTORIES)
    yield
    registry._FACTORIES.clear()
    registry._FACTORIES.update(before)


def test_unknown_provider_lists_known_ones():
    with pytest.raises(ConfigError) as e:
        registry.make_provider("claude", "m", Settings())
    msg = str(e.value)
    assert '"claude"' in msg and "ollama" in msg and "pipeline.yaml" in msg


def test_registered_provider_is_used_by_make_provider(clean_registry):
    fake = FakeProvider(["{}"])
    seen = {}

    def factory(settings, model):
        seen["args"] = (settings, model)
        return fake

    registry.register("fakey", factory)
    s = Settings()
    assert "fakey" in registry.registered_names()
    assert registry.make_provider("fakey", "mm", s) is fake
    assert seen["args"] == (s, "mm")
    registry.unregister("fakey")
    assert "fakey" not in registry.registered_names()


def test_duplicate_registration_raises(clean_registry):
    registry.register("dup", lambda s, m: FakeProvider(["{}"]))
    with pytest.raises(ValueError):
        registry.register("dup", lambda s, m: FakeProvider(["{}"]))
    with pytest.raises(ValueError):
        registry.register("ollama", lambda s, m: FakeProvider(["{}"]))


def test_names_are_sorted(clean_registry):
    registry.register("aaa", lambda s, m: FakeProvider(["{}"]))
    names = registry.registered_names()
    assert names == sorted(names) and names[0] == "aaa"


def test_ollama_is_registered_by_default_and_gets_settings():
    s = Settings(ollama_host="http://127.0.0.1:9999", ollama_timeout_s=77.0, ollama_num_ctx=4096, ollama_think=True)
    p = registry.make_provider("ollama", "llama-x", s)
    assert isinstance(p, OllamaProvider)
    assert (p.host, p.model, p.timeout_s, p.num_ctx, p.think) == ("http://127.0.0.1:9999", "llama-x", 77.0, 4096, True)


def _register_remote(name="remotey"):
    fake = FakeProvider(["{}"], remote=True)
    registry.register(name, lambda s, m: fake)
    return fake


def test_policy_still_blocks_remote_registered_provider_with_cap_zero(tmp_path, conn, clean_registry):
    from tests.test_extract import FIELDS, TEMPLATE, _setup
    from thesis_agent.core.budget import BudgetExceeded, BudgetGuard
    from thesis_agent.core.guard import ConfidentialPaperError, set_confidentiality
    from thesis_agent.stages.extract import extract_paper
    pid, st = _setup(tmp_path, conn)
    set_confidentiality(conn, pid, "confidential")
    fake = _register_remote()
    provider = registry.make_provider("remotey", "m", st)
    assert provider is fake and provider.remote
    with pytest.raises(ConfidentialPaperError):
        extract_paper(conn, pid, provider, st, budget=BudgetGuard(conn, 0.0), fields=FIELDS, template=TEMPLATE)
    assert fake.calls == []
    set_confidentiality(conn, pid, "unclassified")
    with pytest.raises(BudgetExceeded):
        extract_paper(conn, pid, provider, st, budget=BudgetGuard(conn, 0.0), fields=FIELDS, template=TEMPLATE)
    assert fake.calls == []


def test_policy_blocks_remote_registered_provider_for_confidential_paper_even_with_cap(tmp_path, conn, clean_registry):
    from tests.test_extract import FIELDS, TEMPLATE, _setup
    from thesis_agent.core.budget import BudgetGuard
    from thesis_agent.core.guard import ConfidentialPaperError, set_confidentiality
    from thesis_agent.stages.extract import extract_paper
    pid, st = _setup(tmp_path, conn)
    set_confidentiality(conn, pid, "confidential")
    fake = _register_remote()
    with pytest.raises(ConfidentialPaperError):
        extract_paper(conn, pid, registry.make_provider("remotey", "m", st), st, budget=BudgetGuard(conn, 10.0), fields=FIELDS, template=TEMPLATE)
    assert fake.calls == []


def test_names_are_normalised_with_strip_and_lower(clean_registry):
    fake = FakeProvider(["{}"])
    registry.register("  MyBackend ", lambda s, m: fake)
    assert "mybackend" in registry.registered_names() and "  MyBackend " not in registry.registered_names()
    assert registry.make_provider("MYBACKEND", "m", Settings()) is fake
    assert registry.make_provider(" mybackend\n", "m", Settings()) is fake
    with pytest.raises(ValueError):
        registry.register("MyBackend", lambda s, m: fake)
    registry.unregister(" MYbackend ")
    assert "mybackend" not in registry.registered_names()
    assert isinstance(registry.make_provider("Ollama ", "m", Settings()), OllamaProvider)


def test_factory_exception_becomes_a_plain_config_error(clean_registry):
    def broken(settings, model):
        raise KeyError("api_key")

    registry.register("Broken", broken)
    with pytest.raises(ConfigError) as e:
        registry.make_provider("broken", "m", Settings())
    assert str(e.value) == 'The provider "broken" could not be started: \'api_key\'.'
    registry.register("quiet", lambda s, m: (_ for _ in ()).throw(RuntimeError("no key set.")))
    with pytest.raises(ConfigError, match='The provider "quiet" could not be started: no key set.$'):
        registry.make_provider("quiet", "m", Settings())


def test_a_config_error_from_a_factory_is_passed_on_unchanged(clean_registry):
    def refuses(settings, model):
        raise ConfigError("Set THESIS_X first.")

    registry.register("refuses", refuses)
    with pytest.raises(ConfigError) as e:
        registry.make_provider("refuses", "m", Settings())
    assert str(e.value) == "Set THESIS_X first."
