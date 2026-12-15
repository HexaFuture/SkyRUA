"""The board: RoboDojo driven by code typed into a web page, by a person or a computer-use agent.

* ``manager``  the web server: the lobby, a page for every episode, the way from the page to the episode
* ``runs``     the episodes on this machine, from start to verdict; ``cards`` who is on its GPUs
* ``worker``   one episode inside the policy server: runs the cells, hands out the pictures and the state
* ``prompt``   what the page tells whoever writes the code
* ``static``   the pages
"""


def score_of(verdict: dict) -> float | None:
    """RoboDojo's score of an episode (eval_env.py): 100 when it succeeded, else what its process scores give."""
    return 100.0 if verdict.get("success") else verdict.get("progress")
