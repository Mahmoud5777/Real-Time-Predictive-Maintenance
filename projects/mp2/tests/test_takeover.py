"""Reprise du flux d'une zone par un autre Fog (L01)."""
import itertools
import logging

from fog_nodes.common.takeover import ZoneTakeover


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def make(zone, clock, **kw):
    return ZoneTakeover(zone, clock=clock, timeout_seconds=15, **kw)


def settle(clock):
    """Depasse la periode de grace de demarrage."""
    clock.advance(16)


def beat(clock, nodes, alive):
    """Chaque Fog vivant diffuse son heartbeat ; tous les noeuds vivants l'entendent."""
    for zone in alive:
        for node in nodes.values():
            node.record_heartbeat(zone)


def test_each_fog_processes_only_its_own_zone_when_everyone_is_alive():
    clock = Clock(); nodes = {z: make(z, clock) for z in "ABC"}
    settle(clock); beat(clock, nodes, "ABC")
    for z, node in nodes.items():
        assert [x for x in "ABC" if node.should_process(x)] == [z]


def test_zone_is_taken_over_by_next_fog_in_ring_after_timeout():
    clock = Clock(); nodes = {z: make(z, clock) for z in "ABC"}
    settle(clock); beat(clock, nodes, "ABC")
    clock.advance(10); beat(clock, nodes, "BC")           # A se tait
    assert not nodes["B"].should_process("A")              # 10 s < 15 s : pas encore
    clock.advance(6); beat(clock, nodes, "BC")             # 16 s sans heartbeat de A
    assert nodes["B"].should_process("A") is True          # B reprend A
    assert nodes["C"].should_process("A") is False         # C ne reprend pas : un seul proprietaire
    assert nodes["B"].taken_over_zones() == ["A"]


def test_zone_is_released_when_the_original_fog_comes_back():
    clock = Clock(); nodes = {z: make(z, clock) for z in "ABC"}
    settle(clock); beat(clock, nodes, "ABC"); clock.advance(20); beat(clock, nodes, "BC")
    assert nodes["B"].should_process("A")
    beat(clock, nodes, "ABC")                              # A est de retour
    assert not nodes["B"].should_process("A")
    assert nodes["A"].should_process("A")


def test_double_failure_last_fog_serves_everything():
    clock = Clock(); nodes = {z: make(z, clock) for z in "ABC"}
    settle(clock); beat(clock, nodes, "ABC"); clock.advance(20); beat(clock, nodes, "C")
    assert [z for z in "ABC" if nodes["C"].should_process(z)] == ["A", "B", "C"]


def test_startup_grace_period_prevents_everyone_claiming_everything():
    clock = Clock(); node = make("A", clock)               # vient de demarrer, n'a rien entendu
    assert node.should_process("A") and not node.should_process("B") and not node.should_process("C")
    clock.advance(16)                                      # grace ecoulee, B et C jamais entendus
    assert node.should_process("B") and node.should_process("C")


def test_disabled_never_takes_over():
    clock = Clock(); node = make("B", clock, enabled=False)
    settle(clock); clock.advance(60)
    assert node.should_process("B") and not node.should_process("A") and node.taken_over_zones() == []


def test_invalid_or_missing_zone_is_ignored():
    clock = Clock(); node = make("A", clock)
    node.record_heartbeat(None); node.record_heartbeat(""); node.record_heartbeat(42)
    assert node.should_process(None) is False and node.should_process(7) is False


def test_exactly_one_owner_for_every_zone_for_every_set_of_alive_fogs():
    """Propriete cle : quelle que soit la combinaison de pannes, chaque zone a UN seul Fog."""
    for r in (1, 2, 3):
        for alive in itertools.combinations("ABC", r):
            clock = Clock(); nodes = {z: make(z, clock) for z in "ABC"}
            settle(clock); beat(clock, nodes, "ABC"); clock.advance(20); beat(clock, nodes, alive)
            for zone in "ABC":
                owners = [z for z in alive if nodes[z].should_process(zone)]
                assert len(owners) == 1, (alive, zone, owners)


def test_log_transitions_reports_takeover_and_release(caplog):
    clock = Clock(); nodes = {z: make(z, clock) for z in "ABC"}
    logger = logging.getLogger("takeover-test")
    settle(clock); beat(clock, nodes, "ABC"); nodes["B"].log_transitions(logger)
    clock.advance(20); beat(clock, nodes, "BC")
    with caplog.at_level(logging.WARNING, logger="takeover-test"):
        nodes["B"].log_transitions(logger); nodes["B"].log_transitions(logger)   # 2e appel : rien de nouveau
        beat(clock, nodes, "ABC"); nodes["B"].log_transitions(logger)
    messages = [r.getMessage() for r in caplog.records]
    assert len(messages) == 2 and "repris" in messages[0] and "rendu" in messages[1]


def test_from_env(monkeypatch):
    monkeypatch.setenv("FOG_TAKEOVER_ENABLED", "false")
    monkeypatch.setenv("FOG_TAKEOVER_TIMEOUT_SECONDS", "oops")
    monkeypatch.setenv("FOG_TAKEOVER_ZONES", "X, Y")
    node = ZoneTakeover.from_env("X")
    assert (node.enabled, node.timeout_seconds, node.zones) == (False, 15.0, ("X", "Y"))


def test_keep_warm_follows_enabled_flag():
    clock = Clock()
    assert make("A", clock).keep_warm is True
    assert make("A", clock, keep_warm=False).keep_warm is False
    assert make("A", clock, enabled=False).keep_warm is False       # sans reprise, rien a garder au chaud
