"""Real robots on the board, through the service that runs each of them.

A service owns one robot and its cameras, and answers over HTTP: it plans the motions, checks and runs them, and takes
RGB-D pictures.  Two kinds are known (:data:`.kinds.KINDS`): ``urai``, a two-arm PiPER-X behind URAI, and ``franka``, a
single Franka Research 3 behind the service in :mod:`.franka`.

* ``kinds``        what is known of each kind, and how to read what its service says of the robot
* ``robots``       the file that names this machine's robots, and how each one stands
* ``session``      one session with a robot, in a process of its own: what the page talks to; ``eyes`` the pictures it shows
* ``client``       the HTTP requests; ``host`` the ``robot`` calls made of them; ``proxy`` the ``robot`` that cells see
* ``observation``  a service's picture as the cells use it; ``frames`` its angles; ``capsules`` the robot in a picture
* ``franka``       the FR3's service: its kinematics, planner, driver, cameras, and a simulator
"""
