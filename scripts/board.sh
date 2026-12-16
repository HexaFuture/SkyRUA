#!/bin/bash
# Start the board: RoboDojo's robot, and real ones, worked by Python typed into a web page.
#
#   bash scripts/board.sh [--port 28960] [--gpus 0,1] [--per-gpu 1] [--max-runs 8] ...      (--help lists them all)
#
# then open http://127.0.0.1:28960/.  This machine's settings are in config/env.sh (see config/env.example.sh), or in
# the file that SKYRUA_ENV names.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
env_file=${SKYRUA_ENV:-$here/config/env.sh}
[ -f "$env_file" ] || { echo "no settings: copy config/env.example.sh to config/env.sh and edit it (or set SKYRUA_ENV)" >&2; exit 2; }
source "$env_file"
unset DISPLAY XAUTHORITY
for name in POLICY_ENV ${ROBODOJO_ROOT:+EVAL_ENV}; do
    [ -n "${!name:-}" ] || { echo "$name is not set in $env_file" >&2; exit 2; }
done

if [ -n "${ROBODOJO_ROOT:-}" ]; then  # without it the board has real robots only
    # RoboDojo finds the policy in XPolicyLab's folder of policies
    policies="$ROBODOJO_ROOT/XPolicyLab/policy"
    [ -d "$policies" ] || { echo "there is no $policies: is ROBODOJO_ROOT right, and is the XPolicyLab submodule there?" >&2; exit 2; }
    if [ ! -e "$policies/SkyRUA" ]; then
        ln -sfn "$here/xpolicylab/SkyRUA" "$policies/SkyRUA"
        echo "linked $policies/SkyRUA"
    elif [ "$(readlink -f "$policies/SkyRUA")" != "$(readlink -f "$here/xpolicylab/SkyRUA")" ]; then
        echo "note: $policies/SkyRUA leads to $(readlink -f "$policies/SkyRUA"), not to this checkout" >&2
    fi
fi

if [ -x "$POLICY_ENV/bin/python" ]; then  # an environment given by its folder
    python="$POLICY_ENV/bin/python"
else
    set +u  # what some packages run when their environment is activated reads unset variables
    source "$(conda info --base)/etc/profile.d/conda.sh"
    conda activate "$POLICY_ENV"
    set -u
    python=python
fi
export PYTHONPATH="$here${PYTHONPATH:+:$PYTHONPATH}"
cd "$here"
exec "$python" -m skyrua.board.manager "$@"
