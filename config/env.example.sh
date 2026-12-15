# This machine's settings, read by scripts/board.sh:
#
#   cp config/env.example.sh config/env.sh     # config/env.sh is git-ignored; edit the three paths below
#
# (or set SKYRUA_ENV=/path/to/env.sh to use a file elsewhere)

# The RoboDojo checkout: the folder that holds scripts/robodojo.sh and XPolicyLab/
export ROBODOJO_ROOT=/path/to/RoboDojo

# Two Python environments, each a conda environment's name or folder
export POLICY_ENV=skyrua      # the board and the policy server: Python 3.11 with requirements.txt
export EVAL_ENV=RoboDojo      # the simulator: the environment that RoboDojo's installation makes

# A proxy would also catch the connection between the simulator and the policy server
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy ALL_PROXY all_proxy

# Isaac Sim asks for its licence to be accepted; packages from ~/.local stay out of both environments
export ACCEPT_EULA=Y OMNI_KIT_ACCEPT_EULA=YES PRIVACY_CONSENT=N PYTHONNOUSERSITE=1

# A folder for temporary files of our own (IsaacLab writes to $TMPDIR/isaaclab, which in /tmp may be another user's)
export TMPDIR="/tmp/skyrua-$(id -u)"; mkdir -p -m 700 "$TMPDIR"
