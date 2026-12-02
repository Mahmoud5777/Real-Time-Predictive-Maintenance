"""Reprise du flux capteurs d'une zone dont le Fog est tombe.

Chaque Fog ecoute les heartbeats de ses voisins (``mp2/fog/+/status``). Une zone appartient
a son Fog d'origine tant que son heartbeat est frais ; sinon elle revient au premier Fog
vivant dans l'ordre circulaire A -> B -> C -> A (a partir de la zone concernee) :

    zone A : A, B, C      zone B : B, C, A      zone C : C, A, B

Tous les Fog appliquent la meme regle sur les memes heartbeats, donc une zone n'a (en regime
etabli) qu'un seul proprietaire, sans coordinateur ni election. Quand le Fog d'origine
revient, son heartbeat suffit pour que le remplacant relache la zone.

Au demarrage, un voisin jamais entendu est considere vivant pendant ``timeout_seconds``
(periode de grace) pour eviter que tous les Fog se partagent les zones au boot.

Variables d'environnement (valeurs par defaut entre parentheses) :
    FOG_TAKEOVER_ENABLED          (true)   ``false`` : chaque Fog ne traite que sa zone
    FOG_TAKEOVER_TIMEOUT_SECONDS  (15)     absence de heartbeat avant de declarer un Fog mort
    FOG_TAKEOVER_ZONES            (A,B,C)  zones, dans l'ordre circulaire de reprise
    FOG_TAKEOVER_KEEP_WARM        (true)   le Fog de secours memorise (sans scorer) les mesures des
                                           autres zones : apres une reprise, le modele ML n'a pas a
                                           re-attendre ~5 min de prechauffage (resultat neutre sinon)
"""
from __future__ import annotations

import logging
import os
import time
from typing import Callable

_TRUE = {"1", "true", "yes", "on"}


class ZoneTakeover:
    def __init__(
        self,
        own_zone: str,
        zones: tuple[str, ...] = ("A", "B", "C"),
        timeout_seconds: float = 15.0,
        enabled: bool = True,
        keep_warm: bool = True,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.own_zone = own_zone
        self.zones = tuple(zones)
        self.timeout_seconds = float(timeout_seconds)
        self.enabled = enabled
        self.keep_warm = bool(keep_warm) and bool(enabled)
        self._clock = clock
        self._started = clock()
        self._last_seen: dict[str, float] = {}
        self._reported: tuple[str, ...] = ()

    @classmethod
    def from_env(cls, own_zone: str) -> "ZoneTakeover":
        try:
            timeout = float(os.getenv("FOG_TAKEOVER_TIMEOUT_SECONDS", "15"))
        except ValueError:
            timeout = 15.0
        zones = tuple(z.strip() for z in os.getenv("FOG_TAKEOVER_ZONES", "A,B,C").split(",") if z.strip())
        return cls(
            own_zone=own_zone,
            zones=zones or ("A", "B", "C"),
            timeout_seconds=timeout,
            enabled=os.getenv("FOG_TAKEOVER_ENABLED", "true").strip().lower() in _TRUE,
            keep_warm=os.getenv("FOG_TAKEOVER_KEEP_WARM", "true").strip().lower() in _TRUE,
        )

    # -- entrees -----------------------------------------------------------------------------
    def record_heartbeat(self, zone: str | None) -> None:
        """A appeler a chaque heartbeat recu d'un Fog (identifie par sa zone)."""
        if isinstance(zone, str) and zone:
            self._last_seen[zone] = self._clock()

    # -- decisions ---------------------------------------------------------------------------
    def _alive(self, zone: str) -> bool:
        if zone == self.own_zone:
            return True
        last = self._last_seen.get(zone)
        if last is None:
            return self._clock() - self._started <= self.timeout_seconds      # periode de grace
        return self._clock() - last <= self.timeout_seconds

    def owner_of(self, zone: str) -> str | None:
        if zone not in self.zones:
            return self.own_zone if zone == self.own_zone else None
        i = self.zones.index(zone)
        for candidate in self.zones[i:] + self.zones[:i]:
            if self._alive(candidate):
                return candidate
        return None

    def should_process(self, zone: str | None) -> bool:
        """Ce Fog doit-il traiter les mesures de cette zone ?"""
        if not isinstance(zone, str):
            return False
        if not self.enabled:
            return zone == self.own_zone
        return self.owner_of(zone) == self.own_zone

    def taken_over_zones(self) -> list[str]:
        """Zones d'autres Fog que ce Fog traite actuellement a leur place."""
        if not self.enabled:
            return []
        return [z for z in self.zones if z != self.own_zone and self.owner_of(z) == self.own_zone]

    def log_transitions(self, logger: logging.Logger) -> None:
        """Journalise les prises et liberations de zone (a appeler periodiquement)."""
        current = tuple(self.taken_over_zones())
        for zone in current:
            if zone not in self._reported:
                logger.warning("TAKEOVER: zone %s sans Fog actif, flux repris par la zone %s", zone, self.own_zone)
        for zone in self._reported:
            if zone not in current:
                logger.warning("TAKEOVER: zone %s de nouveau active, flux rendu a son Fog", zone)
        self._reported = current
