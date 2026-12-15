"""RoboDojo-side episode loop of SkyRUA (runs in the simulator's Python; stdlib only).

The actions come from code that somebody writes while the episode is on, so this loop differs from a
plain policy loop in three ways:

1. ``get_action`` may answer "wait" (no code moves the robot just now): ask again, the simulation
   stands still meanwhile.
2. An empty answer means that the episode was ended by hand: leave the loop and let RoboDojo judge
   the scene.
3. When the episode is over, ``trial_end`` tells the policy server, with RoboDojo's verdict (success
   and progress).

The observations go to the policy server as RoboDojo returns them, with one addition: the task's name,
the seed and the layout (``additional_info["skyrua"]``), for the page and the episode's record.
"""

from __future__ import annotations

from typing import Any

#: get_action's answer while no code moves the robot: [{"skyrua": "wait"}]; also the key under
#: obs["additional_info"] of the episode's facts
WAIT_KEY = RECORD_KEY = "skyrua"


def _record_facts(env: Any) -> dict:
    """The task, the seed and the layout."""
    facts = {}
    for attr in ("task_name", "eval_seed"):
        value = getattr(env, attr, None)
        if value is not None:
            facts[attr] = value
    seeds = getattr(env, "env_seeds", None)
    if seeds is not None:
        try:
            facts["layout"] = int(seeds[0])
        except (TypeError, IndexError, ValueError):
            pass
    return facts


def _verdict(env: Any) -> dict:
    """RoboDojo's verdict: whether the task succeeded, and its progress score."""
    verdict = _record_facts(env)
    try:
        verdict["success"] = bool(env.success[0])
    except (TypeError, IndexError, AttributeError):
        verdict["success"] = False
    try:  # RoboDojo's progress score (0..100) as it will record it; a plain getter
        scores = env.reward_manager.get_score() if hasattr(env, "get_score") else None
        if scores is not None:
            verdict["progress"] = 100.0 if verdict["success"] else float(scores[0])
    except Exception:  # noqa: BLE001
        pass
    return verdict


def _is_wait(answer: Any) -> bool:
    return (isinstance(answer, (list, tuple)) and len(answer) == 1 and isinstance(answer[0], dict)
            and answer[0].get(WAIT_KEY) == "wait")


def _close_out(env: Any) -> None:
    """The episode was ended by hand, before RoboDojo ended it: run the final judgement now."""
    if env.is_episode_end() or not hasattr(env, "success"):
        return
    running = env.get_running_env_idx_list() if hasattr(env, "get_running_env_idx_list") else [0]
    for idx in running:
        env.success[idx] = False
    env.is_episode_end()


def eval_one_episode(TASK_ENV: Any, model_client: Any) -> None:
    model_client.call(func_name="reset")
    try:
        while not TASK_ENV.is_episode_end():
            obs = TASK_ENV.get_obs()
            extra = dict(obs.get("additional_info") or {})
            extra[RECORD_KEY] = _record_facts(TASK_ENV)
            obs["additional_info"] = extra
            model_client.call(func_name="update_obs", obs=obs)
            answer = model_client.call(func_name="get_action")
            while _is_wait(answer):
                answer = model_client.call(func_name="get_action")
            if not answer:
                break
            for action in answer:
                TASK_ENV.take_action(action)
                if TASK_ENV.is_episode_end():
                    break
    finally:
        _close_out(TASK_ENV)
        verdict = _verdict(TASK_ENV)
        try:
            model_client.call(func_name="trial_end", obs=verdict)
        except Exception as exc:  # noqa: BLE001 - the trial stands either way
            print(f"[SkyRUA] the end of the episode did not reach the policy server: {exc}", flush=True)


def eval_one_episode_batch(TASK_ENV: Any, model_client: Any) -> None:
    n = int(getattr(TASK_ENV, "num_envs", 1) or 1)
    if n > 1:
        raise RuntimeError(f"SkyRUA drives one environment per policy server; got {n} environments. "
                           "Set eval_batch: false in deploy.yml.")
    eval_one_episode(TASK_ENV, model_client)
