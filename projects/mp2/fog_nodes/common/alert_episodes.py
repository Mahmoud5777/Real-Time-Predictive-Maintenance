"""Regroupe les alertes d'une meme panne en un seul episode.

Sans ce regroupement, chaque echantillon anormal (1 par seconde et par machine)
produisait une alerte distincte : une seule panne generait des centaines
d'alertes dans MP3 et dans le dashboard.

Regles (par machine) :
- la premiere prediction anormale ouvre un episode et declenche UNE alerte ;
- tant que l'episode est ouvert, aucune nouvelle alerte, sauf :
    * escalade de severite (WARNING -> CRITICAL) : une alerte supplementaire ;
    * rappel periodique optionnel (``renotify_seconds`` > 0) ;
- l'episode se ferme apres ``clear_samples`` predictions normales consecutives ;
  une nouvelle anomalie ouvre alors un nouvel episode.

Variables d'environnement (valeurs par defaut entre parentheses) :
    FOG_ALERT_DEDUP_ENABLED   (true)  ``false`` rétablit l'ancien comportement
                                      (une alerte par echantillon anormal)
    FOG_ALERT_CLEAR_SAMPLES   (30)    echantillons normaux pour clore l'episode
    FOG_ALERT_RENOTIFY_SECONDS (900)  rappel si la panne dure ; 0 = jamais
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Callable

_SEVERITY_RANK = {"NORMAL": 0, "WARNING": 1, "CRITICAL": 2}
_TRUE = {"1", "true", "yes", "on"}


@dataclass
class _Episode:
    severity_rank: int
    last_alert_at: float
    normal_streak: int = 0


class AlertEpisodeTracker:
    def __init__(
        self,
        enabled: bool = True,
        clear_samples: int = 30,
        renotify_seconds: float = 900.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.enabled = enabled
        self.clear_samples = max(1, int(clear_samples))
        self.renotify_seconds = max(0.0, float(renotify_seconds))
        self._clock = clock
        self._episodes: dict[str, _Episode] = {}

    @classmethod
    def from_env(cls) -> "AlertEpisodeTracker":
        def _number(name: str, default: float) -> float:
            try:
                return float(os.getenv(name, default))
            except ValueError:
                return float(default)

        return cls(
            enabled=os.getenv("FOG_ALERT_DEDUP_ENABLED", "true").strip().lower() in _TRUE,
            clear_samples=int(_number("FOG_ALERT_CLEAR_SAMPLES", 30)),
            renotify_seconds=_number("FOG_ALERT_RENOTIFY_SECONDS", 900),
        )

    def should_alert(self, machine_id: str, anomaly: bool, severity: str) -> bool:
        """A appeler pour CHAQUE prediction (normale ou non) d'une machine."""
        if not self.enabled:
            return bool(anomaly)

        episode = self._episodes.get(machine_id)
        if not anomaly:
            if episode is not None:
                episode.normal_streak += 1
                if episode.normal_streak >= self.clear_samples:
                    del self._episodes[machine_id]
            return False

        rank = _SEVERITY_RANK.get(severity, 0)
        now = self._clock()
        if episode is None:
            self._episodes[machine_id] = _Episode(rank, now)
            return True

        episode.normal_streak = 0
        if rank > episode.severity_rank:
            episode.severity_rank = rank
            episode.last_alert_at = now
            return True
        if self.renotify_seconds and now - episode.last_alert_at >= self.renotify_seconds:
            episode.last_alert_at = now
            return True
        return False

    def open_episodes(self) -> set[str]:
        return set(self._episodes)
