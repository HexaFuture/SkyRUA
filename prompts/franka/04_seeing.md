# 4. Seeing and measuring

You find objects in the pictures yourself and pick their pixels; the cameras measure depth.

A good order of work:
1. **Look.** `robot.look('all', tile=True)` puts the two cameras side by side. To read a pixel you will point
   at, enlarge the region around it: `robot.look('external', crop=(x0, y0, x1, y1), zoom=3)`; what its labels say are
   pixels of the whole picture, so pass them as they are. A click on the page gives the same numbers.
2. **Locate.** Turn the pixel of each point you need (an object's middle, its top, a rim) into a world point with
   `robot.to_world`, and print it. `mm per pixel` is how far a slip of one pixel moves the point.
3. **Check before committing**: `robot.look('external', marks=[('world', p, 'target')])`, then a dry run.

Good to know:
- Shiny, clear and dark surfaces, edges and things very near the camera often have no depth, or a wrong one:
  pick beside the edge, or give `z=` when you know the height, or `pair=` with a second camera (rays more than
  5 mm apart do not show the same point). A missing reading does not mean that the point lies on the table.
- A point on an object's surface is not its middle: look at it from a second camera before you close on it.
- Everything takes a NEW picture. **A pixel of a wrist camera counts only until that hand moves**; a pixel of
  the external camera until the object, or an arm in front of it, does.
- After anything moved, positions from before are stale: look again.
- A warning "that pixel shows the robot itself" means the arm is in front of what you want to see.
- An arm over the table hides what is under and behind it from the external camera: lift it and move it aside.
- `robot.image(cam)` gives the raw picture for your own analysis (colours, cv2).
