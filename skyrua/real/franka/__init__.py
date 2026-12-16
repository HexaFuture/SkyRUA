"""The service for a Franka Research 3 with a Franka Hand: the one owner of its FCI connection and its cameras.

It plans with the FR3's own kinematics (:mod:`.arm`, :mod:`.planner`), runs the motions through franky (:mod:`.driver`)
and answers the requests that :class:`skyrua.real.client.Client` makes.  It runs on the robot's computer:

    python -m skyrua.real.franka.server --sim                       # a kinematic simulator
    python -m skyrua.real.franka.server --rig rig.json              # read-only: it plans and looks, and never moves
    python -m skyrua.real.franka.server --rig rig.json --allow-motion

It listens on 127.0.0.1 unless told otherwise; another address needs a token.  The FCI takes one controlling client, so
nothing else may hold it while the service runs.
"""
