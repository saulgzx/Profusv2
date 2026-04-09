"""profus/combat — Perfiles de combate v2."""
from profus.combat.sadida_v2 import SadidaProfile

PROFILES: dict = {
    "Sadida": SadidaProfile,
}

__all__ = ["SadidaProfile", "PROFILES"]
