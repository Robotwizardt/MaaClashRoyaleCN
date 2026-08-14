import sys

from maa.agent.agent_server import AgentServer
from maa.toolkit import Toolkit

import my_action
import my_reco
import battle_action
import special_battle_action


def resolve_socket_id(args: list[str]) -> str | None:
    for arg in args:
        if arg.startswith("socket_id="):
            return arg.split("=", 1)[1]
    return args[0] if args else None


def main():
    Toolkit.init_option("./")

    socket_id = resolve_socket_id(sys.argv[1:])
    if not socket_id:
        print("Usage: python main.py <socket_id>")
        print("socket_id is provided by AgentIdentifier.")
        sys.exit(1)

    AgentServer.start_up(socket_id)
    AgentServer.join()
    AgentServer.shut_down()


if __name__ == "__main__":
    main()
