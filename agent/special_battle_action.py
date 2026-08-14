import random
import time
from typing import Any, Dict, List

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from battle_action import (
    DEFAULT_CARD_SLOTS,
    DEFAULT_DEPLOY_POSITIONS,
    _is_stopping,
    _load_param,
    _normalize_point_list,
    _return_home_after_battle,
    _run_task_until_hit,
    _task_result_has_hit,
)


DEFAULT_DRAFT_POSITIONS = [[245, 520], [470, 520]]
DEFAULT_EVENT_POSITIONS = [[360, 380], [360, 600]]
DEFAULT_SPECIAL_MODE_ENTRY = [575, 1000]


def _click(controller: Any, point: List[int]) -> bool:
    job = controller.post_click(point[0], point[1]).wait()
    return bool(job.succeeded)


def _wait_random_event_closed(context: Context, param: Dict[str, Any]) -> bool:
    attempts = max(1, int(param.get("event_close_attempts", 60)))
    retry_delay_ms = max(
        0, int(param.get("event_close_retry_delay_ms", 250))
    )

    for attempt in range(attempts):
        result = context.run_task("SpecialRandomEventReady")
        if not _task_result_has_hit(context, result, {"SpecialRandomEventReady"}):
            return True
        if attempt + 1 < attempts:
            time.sleep(retry_delay_ms / 1000)

    return False


def _select_special_mode(
    context: Context,
    controller: Any,
    param: Dict[str, Any],
) -> bool:
    state_retries = max(1, int(param.get("state_retries", 3)))
    retry_delay_ms = max(0, int(param.get("retry_delay_ms", 1000)))

    menu_ready = _run_task_until_hit(
        context,
        "SpecialEventMenuReady",
        {"SpecialEventMenuReady"},
        1,
        0,
    )
    if not menu_ready:
        print(
            "special battle mode: opening event menu at "
            f"{DEFAULT_SPECIAL_MODE_ENTRY}"
        )
        if not _click(controller, DEFAULT_SPECIAL_MODE_ENTRY):
            print("special battle mode failed: event entry click did not succeed")
            return False
        time.sleep(max(0, int(param.get("mode_menu_post_delay_ms", 500))) / 1000)

        if not _run_task_until_hit(
            context,
            "SpecialEventMenuReady",
            {"SpecialEventMenuReady"},
            state_retries,
            retry_delay_ms,
        ):
            print("special battle mode failed: event menu was not confirmed")
            return False

    if not _run_task_until_hit(
        context,
        "SpecialModeSelect",
        {"SpecialModeSelectSuccess"},
        state_retries,
        retry_delay_ms,
    ):
        print("special battle mode failed: KEN event card was not selected")
        return False

    return True


def _choose_random_event(
    context: Context,
    controller: Any,
    event_positions: List[List[int]],
    param: Dict[str, Any],
) -> bool:
    event_position = random.choice(event_positions)
    print(f"special battle random event: position={event_position}")
    if not _click(controller, event_position):
        print("special battle random event failed: controller click did not succeed")
        return False

    event_post_delay_ms = max(
        0, int(param.get("event_post_delay_ms", 300))
    )
    time.sleep(event_post_delay_ms / 1000)
    if not _wait_random_event_closed(context, param):
        print("special battle random event failed: overlay did not close")
        return False
    return True


def _run_special_draft(
    context: Context,
    controller: Any,
    param: Dict[str, Any],
    draft_positions: List[List[int]],
) -> bool:
    draft_card_count = max(1, int(param.get("draft_card_count", 4)))
    draft_attempts = max(1, int(param.get("draft_attempts", 8)))
    draft_retry_delay_ms = max(
        0, int(param.get("draft_retry_delay_ms", 250))
    )
    draft_post_delay_ms = max(
        0, int(param.get("draft_post_delay_ms", 250))
    )

    for card_index in range(draft_card_count):
        if not _run_task_until_hit(
            context,
            "SpecialDraftCardReady",
            {"SpecialDraftCardReady"},
            draft_attempts,
            draft_retry_delay_ms,
        ):
            print(
                "special battle draft failed: card prompt was not found, "
                f"index={card_index + 1}"
            )
            return False

        card_position = random.choice(draft_positions)
        print(
            f"special battle draft card {card_index + 1}/{draft_card_count}: "
            f"position={card_position}"
        )
        if not _click(controller, card_position):
            print("special battle draft failed: controller click did not succeed")
            return False
        time.sleep(draft_post_delay_ms / 1000)

    return True


def _wait_special_battle_ready(
    context: Context,
    controller: Any,
    param: Dict[str, Any],
    event_positions: List[List[int]],
) -> bool:
    attempts = max(1, int(param.get("battle_ready_attempts", 20)))
    retry_delay_ms = max(
        0, int(param.get("battle_ready_retry_delay_ms", 250))
    )

    for attempt in range(attempts):
        event_result = context.run_task("SpecialRandomEventReady")
        if _task_result_has_hit(
            context, event_result, {"SpecialRandomEventReady"}
        ):
            if not _choose_random_event(
                context, controller, event_positions, param
            ):
                return False
            continue

        battle_result = context.run_task("SpecialBattleInProgress")
        if _task_result_has_hit(
            context, battle_result, {"SpecialBattleInProgress"}
        ):
            return True

        if attempt + 1 < attempts:
            time.sleep(retry_delay_ms / 1000)

    print("special battle failed: battle screen was not confirmed")
    return False


def _run_special_battle(
    context: Context,
    controller: Any,
    param: Dict[str, Any],
    card_slots: List[List[int]],
    deploy_positions: List[List[int]],
    event_positions: List[List[int]],
) -> str:
    max_rounds = max(1, int(param.get("max_rounds", 2000)))
    max_battle_duration_ms = max(
        60000, int(param.get("max_battle_duration_ms", 420000))
    )
    finish_check_interval = max(1, int(param.get("finish_check_interval", 4)))
    wait_interval_ms = max(0, int(param.get("wait_interval_ms", 25)))
    select_to_deploy_delay_ms = max(
        0, int(param.get("select_to_deploy_delay_ms", 75))
    )
    post_deploy_delay_ms = max(0, int(param.get("post_deploy_delay_ms", 100)))
    play_count = 0

    print(
        "special battle started: "
        f"max_rounds={max_rounds}, max_battle_duration_ms={max_battle_duration_ms}, "
        f"finish_check_interval={finish_check_interval}, "
        f"wait_interval_ms={wait_interval_ms}"
    )

    started_at = time.monotonic()
    for round_index in range(max_rounds):
        if _is_stopping(context):
            print("special battle stopped: tasker is stopping")
            return "stopped"

        if (time.monotonic() - started_at) * 1000 >= max_battle_duration_ms:
            break

        event_result = context.run_task("SpecialRandomEventReady")
        if _task_result_has_hit(
            context, event_result, {"SpecialRandomEventReady"}
        ):
            if not _choose_random_event(
                context, controller, event_positions, param
            ):
                return "event_failed"
            continue

        if round_index % finish_check_interval == 0 and _task_result_has_hit(
            context,
            context.run_task("BattleFinished"),
            {"BattleFinished"},
        ):
            print("special battle finished: result screen detected")
            return "finished"

        elixir_result = context.run_task("BattleElixirReady")
        if _task_result_has_hit(context, elixir_result, {"BattleElixirReady"}):
            card_slot = card_slots[play_count % len(card_slots)]
            deploy_position = random.choice(deploy_positions)
            print(
                f"special battle round {round_index + 1}: elixir ready, "
                f"slot={card_slot}, deploy={deploy_position}"
            )

            if not _click(controller, card_slot):
                print("special battle card selection failed")
                return "action_failed"
            time.sleep(select_to_deploy_delay_ms / 1000)
            if not _click(controller, deploy_position):
                print("special battle card deployment failed")
                return "action_failed"
            time.sleep(post_deploy_delay_ms / 1000)
            play_count += 1
        else:
            time.sleep(wait_interval_ms / 1000)

    if _task_result_has_hit(
        context,
        context.run_task("BattleFinished"),
        {"BattleFinished"},
    ):
        print("special battle finished: result screen detected at battle limit")
        return "finished"

    print("special battle stopped: battle limit reached before result screen")
    return "round_limit"


@AgentServer.custom_action("special_battle_loop")
class SpecialBattleLoopAction(CustomAction):
    def run(
        self,
        context: Context,
        argv: CustomAction.RunArg,
    ) -> bool:
        param = _load_param(getattr(argv, "custom_action_param", None))
        max_battles = max(0, int(param.get("max_battles", 0)))
        state_retries = max(1, int(param.get("state_retries", 3)))
        retry_delay_ms = max(0, int(param.get("retry_delay_ms", 1000)))
        card_slots = _normalize_point_list(param.get("card_slots")) or DEFAULT_CARD_SLOTS
        deploy_positions = (
            _normalize_point_list(param.get("deploy_positions"))
            or DEFAULT_DEPLOY_POSITIONS
        )
        draft_positions = (
            _normalize_point_list(param.get("draft_positions"))
            or DEFAULT_DRAFT_POSITIONS
        )
        event_positions = (
            _normalize_point_list(param.get("event_positions"))
            or DEFAULT_EVENT_POSITIONS
        )
        battle_count = 0
        controller = context.tasker.controller

        print(
            "special battle loop started: "
            f"max_battles={max_battles}, draft_positions={draft_positions}, "
            f"event_positions={event_positions}"
        )

        if not _select_special_mode(context, controller, param):
            if _is_stopping(context):
                return True
            print("special battle loop failed: mode selection was not confirmed")
            return False

        print("special battle loop mode selection completed")

        while not _is_stopping(context):
            battle_number = battle_count + 1
            print(f"special battle loop battle {battle_number}: starting")

            if not _run_task_until_hit(
                context,
                "BattleStart",
                {"BattleStart"},
                state_retries,
                retry_delay_ms,
            ):
                if _is_stopping(context):
                    return True
                print("special battle loop failed: battle start was not found")
                return False

            if not _run_special_draft(
                context, controller, param, draft_positions
            ):
                return False

            if not _wait_special_battle_ready(
                context, controller, param, event_positions
            ):
                return False

            battle_status = _run_special_battle(
                context,
                controller,
                param,
                card_slots,
                deploy_positions,
                event_positions,
            )
            if battle_status == "stopped":
                return True
            if battle_status != "finished":
                print(
                    "special battle loop failed: "
                    f"battle status={battle_status}"
                )
                return False

            if not _run_task_until_hit(
                context,
                "BattleContinue",
                {"BattleContinue"},
                state_retries,
                retry_delay_ms,
            ):
                if _is_stopping(context):
                    return True
                print("special battle loop failed: continue was not found")
                return False

            if not _return_home_after_battle(context, param):
                if _is_stopping(context):
                    return True
                print("special battle loop failed: home screen did not stabilize")
                return False

            battle_count += 1
            print(f"special battle loop battle {battle_count}: completed")
            if max_battles and battle_count >= max_battles:
                print("special battle loop stopped: configured battle limit reached")
                return True

        print("special battle loop stopped: tasker is stopping")
        return True
