import json
import random
import time
from typing import Any, Dict, List, Optional, Set

from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction
from maa.context import Context


def _load_param(raw_param: Any) -> Dict[str, Any]:
    if raw_param is None:
        return {}
    if isinstance(raw_param, dict):
        return raw_param
    if isinstance(raw_param, str):
        try:
            data = json.loads(raw_param)
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}
    return {}


def _node_name(node: Any) -> Optional[str]:
    if isinstance(node, dict):
        return node.get("name")
    return getattr(node, "name", None)


def _node_completed(node: Any) -> bool:
    if isinstance(node, dict):
        return bool(node.get("completed"))
    return bool(getattr(node, "completed", False))


def _recognition_hit(node: Any) -> bool:
    recognition = node.get("recognition") if isinstance(node, dict) else getattr(node, "recognition", None)
    if recognition is None:
        return False
    if isinstance(recognition, dict):
        if recognition.get("hit"):
            return True
        filtered_results = recognition.get("filtered_results")
        if filtered_results is None:
            detail = recognition.get("detail")
            if isinstance(detail, dict):
                filtered_results = detail.get("filtered")
        return bool(filtered_results)

    if getattr(recognition, "hit", False):
        return True
    filtered_results = getattr(recognition, "filtered_results", None)
    if filtered_results is None:
        detail = getattr(recognition, "detail", None)
        filtered_results = getattr(detail, "filtered", None) if detail else None
    return bool(filtered_results)


def _task_result_has_hit(context: Context, result: Any, names: Set[str]) -> bool:
    nodes = getattr(result, "nodes", None)
    if isinstance(result, dict):
        nodes = result.get("nodes")

    if not nodes:
        node_ids = getattr(result, "node_id_list", None)
        if isinstance(result, dict):
            node_ids = result.get("node_id_list")
        if node_ids:
            nodes = [context.tasker.get_node_detail(node_id) for node_id in node_ids]
            nodes = [node for node in nodes if node is not None]

    if not nodes:
        return False

    for node in nodes:
        if _node_name(node) not in names:
            continue
        if _node_completed(node) or _recognition_hit(node):
            return True
    return False


def _normalize_point_list(raw_points: Any) -> List[List[int]]:
    if not isinstance(raw_points, list):
        return []

    points = []
    for raw_point in raw_points:
        if not isinstance(raw_point, list) or len(raw_point) != 2:
            continue
        try:
            points.append([int(raw_point[0]), int(raw_point[1])])
        except (TypeError, ValueError):
            continue
    return points


DEFAULT_CARD_SLOTS = [
    [225, 1145],
    [360, 1145],
    [505, 1145],
    [630, 1145],
]

DEFAULT_DEPLOY_POSITIONS = [[360, 665]]


def _is_stopping(context: Context) -> bool:
    return bool(getattr(context.tasker, "stopping", False))


def _run_task_until_hit(
    context: Context,
    entry: str,
    names: Set[str],
    attempts: int,
    retry_delay_ms: int,
) -> bool:
    for attempt in range(max(1, attempts)):
        if _is_stopping(context):
            return False

        result = context.run_task(entry)
        if _task_result_has_hit(context, result, names):
            return True

        if attempt + 1 < attempts:
            time.sleep(max(0, retry_delay_ms) / 1000)

    return False


def _run_single_battle(context: Context, param: Dict[str, Any]) -> str:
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
    card_slots = _normalize_point_list(param.get("card_slots")) or DEFAULT_CARD_SLOTS
    deploy_positions = (
        _normalize_point_list(param.get("deploy_positions")) or DEFAULT_DEPLOY_POSITIONS
    )
    play_count = 0

    print(
        "battle started: "
        f"max_rounds={max_rounds}, max_battle_duration_ms={max_battle_duration_ms}, "
        f"finish_check_interval={finish_check_interval}, "
        f"wait_interval_ms={wait_interval_ms}, "
        f"select_to_deploy_delay_ms={select_to_deploy_delay_ms}, "
        f"post_deploy_delay_ms={post_deploy_delay_ms}, "
        f"card_slots={card_slots}, deploy_positions={deploy_positions}"
    )

    started_at = time.monotonic()
    controller = context.tasker.controller
    for round_index in range(max_rounds):
        if _is_stopping(context):
            print("battle stopped: tasker is stopping")
            return "stopped"

        if (time.monotonic() - started_at) * 1000 >= max_battle_duration_ms:
            break

        elixir_result = context.run_task("BattleElixirReady")
        if _task_result_has_hit(context, elixir_result, {"BattleElixirReady"}):
            card_slot = card_slots[play_count % len(card_slots)]
            deploy_position = random.choice(deploy_positions)
            print(
                f"battle round {round_index + 1}: elixir ready, "
                f"slot={card_slot}, deploy={deploy_position}"
            )

            select_job = controller.post_click(card_slot[0], card_slot[1]).wait()
            if not select_job.succeeded:
                print("battle card selection failed: controller click did not succeed")
                continue

            time.sleep(select_to_deploy_delay_ms / 1000)
            deploy_job = controller.post_click(
                deploy_position[0], deploy_position[1]
            ).wait()
            if not deploy_job.succeeded:
                print("battle card deployment failed: controller click did not succeed")
                continue

            time.sleep(post_deploy_delay_ms / 1000)
            play_count += 1
        else:
            if round_index % finish_check_interval == 0 and _task_result_has_hit(
                context, context.run_task("BattleFinished"), {"BattleFinished"}
            ):
                print("battle finished: result screen detected")
                return "finished"
            time.sleep(wait_interval_ms / 1000)

    if _task_result_has_hit(
        context, context.run_task("BattleFinished"), {"BattleFinished"}
    ):
        print("battle finished: result screen detected at battle limit")
        return "finished"

    print("battle stopped: battle limit reached before result screen")
    return "round_limit"


def _dismiss_ad_if_present(context: Context, param: Dict[str, Any]) -> bool:
    attempts = max(1, int(param.get("ad_close_attempts", 2)))
    delay_ms = max(0, int(param.get("ad_close_delay_ms", 300)))
    closed = False

    for attempt in range(attempts):
        if _is_stopping(context):
            return closed

        result = context.run_task("BattleAdClose")
        if not _task_result_has_hit(context, result, {"BattleAdClose"}):
            break

        closed = True
        print(
            "battle ad closed: "
            f"attempt {attempt + 1}/{attempts}"
        )
        if attempt + 1 < attempts:
            time.sleep(delay_ms / 1000)

    return closed


def _return_home_after_battle(context: Context, param: Dict[str, Any]) -> bool:
    max_reward_advances = max(0, int(param.get("max_reward_advances", 12)))
    home_stability_delay_ms = max(
        0, int(param.get("home_stability_delay_ms", 3000))
    )

    for advance_index in range(max_reward_advances + 1):
        if _is_stopping(context):
            return False

        _dismiss_ad_if_present(context, param)

        first_home_hit = _run_task_until_hit(
            context,
            "BattleHomeReady",
            {"BattleHomeReady"},
            1,
            0,
        )
        if first_home_hit:
            time.sleep(home_stability_delay_ms / 1000)
            if _run_task_until_hit(
                context,
                "BattleHomeReady",
                {"BattleHomeReady"},
                1,
                0,
            ):
                return True

        if advance_index >= max_reward_advances:
            break

        print(
            "battle_loop post-battle reward: "
            f"advance {advance_index + 1}/{max_reward_advances}"
        )
        context.run_task("BattleRewardAdvance")
        _dismiss_ad_if_present(context, param)

    return False


@AgentServer.custom_action("battle_auto")
class BattleAutoAction(CustomAction):
    def run(
        self,
        context: Context,
        argv: CustomAction.RunArg,
    ) -> bool:
        param = _load_param(getattr(argv, "custom_action_param", None))
        return _run_single_battle(context, param) != "stopped"


@AgentServer.custom_action("battle_loop")
class BattleLoopAction(CustomAction):
    def run(
        self,
        context: Context,
        argv: CustomAction.RunArg,
    ) -> bool:
        param = _load_param(getattr(argv, "custom_action_param", None))
        max_battles = max(0, int(param.get("max_battles", 0)))
        state_retries = max(1, int(param.get("state_retries", 3)))
        retry_delay_ms = max(0, int(param.get("retry_delay_ms", 1000)))
        battle_count = 0

        print(
            "battle_loop started: "
            f"max_battles={max_battles}, state_retries={state_retries}"
        )

        if not _run_task_until_hit(
            context,
            "ModeSelect",
            {"ModeSelectSuccess"},
            state_retries,
            retry_delay_ms,
        ):
            if _is_stopping(context):
                return True
            print("battle_loop failed: mode selection was not confirmed")
            return False

        print("battle_loop mode selection completed")

        while not _is_stopping(context):
            battle_number = battle_count + 1
            print(f"battle_loop battle {battle_number}: starting matchmaking")

            if not _run_task_until_hit(
                context,
                "BattleStart",
                {"BattleStart"},
                state_retries,
                retry_delay_ms,
            ):
                if _is_stopping(context):
                    return True
                print("battle_loop failed: battle start button was not found")
                return False

            if not _run_task_until_hit(
                context,
                "BattleInProgress",
                {"BattleInProgress"},
                state_retries,
                retry_delay_ms,
            ):
                if _is_stopping(context):
                    return True
                print("battle_loop failed: battle screen was not confirmed")
                return False

            battle_status = _run_single_battle(context, param)
            if battle_status == "stopped":
                return True
            if battle_status != "finished":
                print("battle_loop failed: battle result was not detected in time")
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
                print("battle_loop failed: result confirmation was not found")
                return False

            _dismiss_ad_if_present(context, param)

            if not _return_home_after_battle(context, param):
                if _is_stopping(context):
                    return True
                print("battle_loop failed: home screen did not stabilize")
                return False

            battle_count += 1
            print(f"battle_loop battle {battle_count}: completed")

            if max_battles and battle_count >= max_battles:
                print("battle_loop stopped: configured battle limit reached")
                return True

        print("battle_loop stopped: tasker is stopping")
        return True
