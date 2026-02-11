from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import FastAPI, Request
from pydantic import BaseModel


class Tower(BaseModel):
    playerId: int
    hp: int
    armor: int = 0
    resources: Optional[int] = None
    level: int


class CombatAction(BaseModel):
    targetId: int
    troopCount: int


class ActionWrapper(BaseModel):
    playerId: int
    action: CombatAction


class DiplomacyAction(BaseModel):
    allyId: int
    attackTargetId: Optional[int] = None


class DiplomacyWrapper(BaseModel):
    playerId: int
    action: DiplomacyAction


class NegotiateRequest(BaseModel):
    gameId: int
    turn: int
    playerTower: Tower
    enemyTowers: List[Tower]
    combatActions: List[ActionWrapper] = []


class CombatRequest(BaseModel):
    gameId: int
    turn: int
    playerTower: Tower
    enemyTowers: List[Tower]
    diplomacy: List[DiplomacyWrapper] = []
    previousAttacks: List[ActionWrapper] = []


app = FastAPI()

GameState = Dict[int, Dict[str, Any]]
STATE: GameState = {}


@app.middleware("http")
async def log_requests(request: Request, call_next):
    print("[KW-BOT] Mega ogudor")
    return await call_next(request)


def upgrade_cost(level: int) -> int:
    return int(round(50 * (1.75 ** (level - 1))))


def get_game_state(game_id: int) -> Dict[str, Any]:
    if game_id not in STATE:
        STATE[game_id] = {"players": {}}
    return STATE[game_id]


def note_aggression(game_id: int, player_id: int, turn: int, target_id: Optional[int]) -> None:
    game_state = get_game_state(game_id)
    players = game_state["players"]
    if player_id not in players:
        players[player_id] = {"aggression": 0, "last_action_turn": 0, "last_target": None}
    players[player_id]["last_action_turn"] = turn
    players[player_id]["last_target"] = target_id
    if target_id is not None:
        players[player_id]["aggression"] += 1.0


def aggression_score(game_id: int, player_id: int) -> float:
    game_state = get_game_state(game_id)
    return float(game_state["players"].get(player_id, {}).get("aggression", 0.0))


def last_action_turn(game_id: int, player_id: int) -> int:
    game_state = get_game_state(game_id)
    return int(game_state["players"].get(player_id, {}).get("last_action_turn", 0))


def alive_enemies(enemy_towers: List[Tower]) -> List[Tower]:
    return [t for t in enemy_towers if t.hp > 0]


def select_target(game_id: int, enemy_towers: List[Tower]) -> Optional[Tower]:
    candidates = alive_enemies(enemy_towers)
    if not candidates:
        return None

    def score(tower: Tower) -> float:
        aggro = aggression_score(game_id, tower.playerId)
        score_val = aggro * 30.0
        score_val += (100 - tower.hp) * 0.5
        score_val += tower.level * 5.0
        score_val -= tower.armor * 0.3
        return score_val

    return max(candidates, key=score)


def choose_ally(game_id: int, player_id: int, enemy_towers: List[Tower]) -> Optional[int]:
    candidates = [t for t in enemy_towers if t.hp > 0 and t.playerId != player_id]
    if not candidates:
        return None
    candidates.sort(key=lambda t: (aggression_score(game_id, t.playerId), -t.level, -t.hp))
    return candidates[0].playerId


@app.get("/healthz")
def healthz():
    return {"status": "OK"}


@app.get("/info")
def info():
    return {"name": "Mega ogudor", "strategy": "AI-trapped-strategy", "version": "1.0"}


@app.post("/negotiate")
def negotiate(payload: NegotiateRequest):
    for action in payload.combatActions:
        note_aggression(payload.gameId, action.playerId, payload.turn, action.action.targetId)

    my_id = payload.playerTower.playerId
    target = select_target(payload.gameId, payload.enemyTowers)
    ally_id = choose_ally(payload.gameId, my_id, payload.enemyTowers)
    if ally_id is None:
        return []
    if target is None or target.playerId == ally_id:
        return [{"allyId": ally_id}]
    return [{"allyId": ally_id, "attackTargetId": target.playerId}]


@app.post("/combat")
def combat(payload: CombatRequest):
    for attack in payload.previousAttacks:
        note_aggression(payload.gameId, attack.playerId, payload.turn, attack.action.targetId)

    my_tower = payload.playerTower
    resources = int(my_tower.resources or 0)
    actions: List[Dict[str, Any]] = []

    incoming_attacks = [
        attack for attack in payload.previousAttacks if attack.action.targetId == my_tower.playerId
    ]
    high_threat = bool(incoming_attacks) or any(
        aggression_score(payload.gameId, t.playerId) >= 2 for t in payload.enemyTowers
    )

    if high_threat and resources >= 5 and my_tower.armor < 15:
        armor_amount = min(15 - my_tower.armor, max(5, int(resources * 0.25)))
        armor_amount = max(1, armor_amount)
        if armor_amount <= resources:
            actions.append({"type": "armor", "amount": armor_amount})
            resources -= armor_amount

    upgrade_cost_value = upgrade_cost(my_tower.level)
    should_upgrade = (
        resources >= upgrade_cost_value
        and my_tower.hp > 30
        and (payload.turn <= 18 or (payload.turn <= 24 and my_tower.level < 4))
    )
    if should_upgrade:
        actions.append({"type": "upgrade"})
        resources -= upgrade_cost_value

    target = select_target(payload.gameId, payload.enemyTowers)
    if target is not None and resources >= 10:
        troop_count = max(10, int(resources * 0.7))
        troop_count = min(troop_count, resources)
        actions.append(
            {"type": "attack", "targetId": target.playerId, "troopCount": troop_count}
        )
        resources -= troop_count

    return actions
