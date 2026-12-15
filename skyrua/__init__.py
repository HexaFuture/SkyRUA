"""SkyRUA: RoboDojo's two-arm table, worked by Python that a person or a computer-use agent types into a web page.

Packages:
  board    the web pages, the episodes on this machine and on others, one episode inside RoboDojo's policy server
  kernel   the sandboxed process that runs the cells of code, and its link to the host
  robot    the ``robot`` object that the cells use: its calls, what they return and how that prints
  motion   arm kinematics, inverse kinematics, paths, the action executor
  vision   camera models, depth from several pictures, pixels and world points, drawings on pictures
  xpl      the XPolicyLab adapter: observations in, actions out
"""

__version__ = "0.1.0"
