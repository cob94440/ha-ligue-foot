"""Capteurs pour l'intégration Ligue Foot."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_TEAM_NAME, DOMAIN, LEAGUES
from .coordinator import LigueFootCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Crée les capteurs pour cette entrée."""
    coordinator: LigueFootCoordinator = hass.data[DOMAIN][entry.entry_id]
    team_name = entry.data[CONF_TEAM_NAME]

    async_add_entities(
        [
            LigueFootNextMatchSensor(coordinator, entry, team_name),
            LigueFootStandingsSensor(coordinator, entry, team_name),
            LigueFootFormSensor(coordinator, entry, team_name),
            LigueFootSyncStatusSensor(coordinator, entry, team_name),
        ]
    )


class LigueFootBaseSensor(CoordinatorEntity[LigueFootCoordinator], SensorEntity):
    """Capteur de base avec device info commun."""

    def __init__(
        self,
        coordinator: LigueFootCoordinator,
        entry: ConfigEntry,
        team_name: str,
        unique_suffix: str,
    ) -> None:
        """Initialise le capteur."""
        super().__init__(coordinator)
        self._entry = entry
        self._team_name = team_name
        self._league_name = LEAGUES.get(entry.data.get("league", ""), {}).get("name", "Ligue")
        self._attr_unique_id = f"{entry.entry_id}_{unique_suffix}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"Ligue Foot · {team_name}",
            manufacturer="ESPN",
            model=self._league_name,
        )


class LigueFootNextMatchSensor(LigueFootBaseSensor):
    """Capteur : prochain match de l'équipe."""

    _attr_icon = "mdi:soccer"

    def __init__(self, coordinator, entry, team_name) -> None:
        """Initialise."""
        super().__init__(coordinator, entry, team_name, "next_match")
        self._attr_name = f"{team_name} — Prochain match"

    @property
    def native_value(self) -> str | None:
        """Retourne la date du prochain match comme état principal."""
        match = self.coordinator.data.get("live_match") or self.coordinator.data.get("next_match")
        if not match:
            return None
        date: datetime | None = match.get("date")
        return date.isoformat() if date else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose les détails du match (compatibles cartes natives et ligue-foot-cards)."""
        match = self.coordinator.data.get("live_match") or self.coordinator.data.get("next_match")
        if not match:
            return {
                "team": self._team_name,
                "league": self._league_name,
            }
        date: datetime | None = match.get("date")
        at_home = str(match.get("home_id", "")) == str(self.coordinator.team_id)
        opponent = match.get("away_team") if at_home else match.get("home_team")
        team_logo = match.get("home_team_logo") if at_home else match.get("away_team_logo")
        return {
            "team": self._team_name,
            "team_logo": team_logo,
            "league": self._league_name,
            "kickoff": date.isoformat() if date else None,
            "at_home": at_home,
            "opponent": opponent,
            "home_team": match.get("home_team"),
            "home_team_logo": match.get("home_team_logo"),
            "home_logo": match.get("home_team_logo"),
            "home_score": match.get("home_score"),
            "away_team": match.get("away_team"),
            "away_team_logo": match.get("away_team_logo"),
            "away_logo": match.get("away_team_logo"),
            "away_score": match.get("away_score"),
            "venue": match.get("venue"),
            "matchday": match.get("matchday"),
            "status": match.get("status"),
            "match_state": match.get("state", "pre"),
        }


class LigueFootStandingsSensor(LigueFootBaseSensor):
    """Capteur : classement complet de la ligue."""

    _attr_icon = "mdi:trophy"

    def __init__(self, coordinator, entry, team_name) -> None:
        """Initialise."""
        super().__init__(coordinator, entry, team_name, "standings")
        self._attr_name = f"{self._league_name} — Classement"

    @property
    def native_value(self) -> int | None:
        """Retourne la position de l'équipe dans le classement."""
        standings = self.coordinator.data.get("standings")
        if not standings:
            return None
        return self._find_team_position(standings)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose le classement complet."""
        standings = self.coordinator.data.get("standings")
        if not standings:
            return {"league": self._league_name, "table": []}
        return {
            "league": self._league_name,
            "table": self._extract_table(standings),
        }

    @staticmethod
    def _get_sorted_entries(standings: dict) -> list[dict]:
        """Extrait et trie les entrées de classement par rang (children[0] ou racine)."""
        entries: list[dict] = []
        children = standings.get("children")
        if isinstance(children, list) and children:
            for child in children:
                child_entries = child.get("standings", {}).get("entries", [])
                if child_entries:
                    entries.extend(child_entries)
        if not entries:
            entries = standings.get("standings", {}).get("entries", [])

        def _rank_key(entry: dict) -> int:
            for s in entry.get("stats", []):
                if s.get("name") == "rank" and s.get("value") is not None:
                    try:
                        return int(float(s["value"]))
                    except (ValueError, TypeError):
                        pass
            return 999

        return sorted(entries, key=_rank_key)

    def _find_team_position(self, standings: dict) -> int | None:
        """Trouve la position de l'équipe dans le classement ESPN."""
        try:
            entries = self._get_sorted_entries(standings)
            for i, entry in enumerate(entries, 1):
                if str(entry.get("team", {}).get("id")) == str(self.coordinator.team_id):
                    stats = {s["name"]: s.get("value") for s in entry.get("stats", [])}
                    return int(stats.get("rank") or i)
        except Exception:  # noqa: BLE001
            pass
        return None

    def _extract_table(self, standings: dict) -> list[dict]:
        """Extrait le tableau de classement complet."""
        try:
            entries = self._get_sorted_entries(standings)
            table = []
            for i, entry in enumerate(entries, 1):
                team = entry.get("team", {})
                stats = {s["name"]: s.get("value") for s in entry.get("stats", [])}
                rank = int(stats.get("rank") or i)
                gd = int(stats.get("pointDifferential") or 0)
                note = entry.get("note") or {}
                table.append({
                    "position": rank,
                    "rank": rank,
                    "team": team.get("displayName"),
                    "logo": team.get("logos", [{}])[0].get("href") if team.get("logos") else "",
                    "zone": note.get("color"),
                    "zone_desc": note.get("description"),
                    "points": int(stats.get("points") or 0),
                    "played": int(stats.get("gamesPlayed") or 0),
                    "wins": int(stats.get("wins") or 0),
                    "draws": int(stats.get("ties") or 0),
                    "losses": int(stats.get("losses") or 0),
                    "gd": gd,
                    "goal_diff": gd,
                })
            return table
        except Exception:  # noqa: BLE001
            return []


class LigueFootFormSensor(LigueFootBaseSensor):
    """Capteur : forme récente de l'équipe (5 derniers matchs)."""

    _attr_icon = "mdi:chart-line"

    def __init__(self, coordinator, entry, team_name) -> None:
        """Initialise."""
        super().__init__(coordinator, entry, team_name, "form")
        self._attr_name = f"{team_name} — Forme"

    @property
    def native_value(self) -> str | None:
        """Retourne la forme sous forme de chaîne (ex: W W D L W)."""
        form = self.coordinator.data.get("team_form", [])
        return " ".join(form) if form else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose la liste détaillée."""
        form_wdl = self.coordinator.data.get("team_form", [])
        tr = {"W": "V", "D": "N", "L": "D"}
        form_fr = [tr.get(r, r) for r in form_wdl]
        return {
            "team": self._team_name,
            "league": self._league_name,
            "results": form_wdl,
            "form": form_fr,
        }


class LigueFootSyncStatusSensor(LigueFootBaseSensor):
    """Capteur : état de synchronisation avec ESPN."""

    _attr_icon = "mdi:cloud-sync"

    def __init__(self, coordinator, entry, team_name) -> None:
        """Initialise."""
        super().__init__(coordinator, entry, team_name, "sync_status")
        self._attr_name = f"{team_name} — Sync"

    @property
    def native_value(self) -> str:
        """Retourne l'état de synchronisation."""
        return self.coordinator.sync_status
