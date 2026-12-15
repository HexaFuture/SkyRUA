# 4. Seeing and measuring

There is no depth camera: 3-D positions come from the pictures and the camera models. You find objects
in the pictures yourself and pick their pixels.

A good order of work:
1. **Look.** `robot.look('all', tile=True)` puts the three cameras side by side in one picture.
   `robot.look('head', grid=True)` draws a pixel grid. To read a pixel you will point at, enlarge
   the region around it: `robot.look('head', crop=(x0, y0, x1, y1), zoom=3)`. Pixels read there are
   about twice as precise as from the whole picture (around 1 pixel; the grid does not help); the
   labels on an enlarged picture are still full-picture pixels, so pass what you read as it is.
2. **Locate.** Pick the pixel of each point you need (an object's middle, its top, a rim, a slot)
   and turn it into a world point with `robot.to_world` (below).
3. **Check before committing** a motion near objects: draw the target -
   `robot.look('head', marks=[('world', xyz, 'target')])` - or ask `robot.to_pixel(xyz, cam)`.

Good to know:
- Everything reads the CURRENT pictures. After anything moved, positions from before are stale.
- At the start the wrist cameras look forward along the table: they do not see what is close to
  the robot or under a gripper. An arm over the table hides from the head camera what is behind
  and under it; lift it and move it aside before looking there.
- Work out where a held object is from the gripper.
- For a closer view of an object, hover a wrist camera about 25 cm over it: usually the grasp point
  straight over the object at pitch 60 and z 0.95 (15 cm above a taller top):
  `robot.goto(arm, (x, y, 0.95), pitch=60, yaw=0)`. An arm right over an object near the robot
  hides it from the head camera, and what a gripper holds hides what lies under it from that arm's
  own wrist camera. An object you set down lies about where you released it (shifted by where it
  hung in the gripper): aim there and check with a picture.
- `robot.to_world(cam, (x, y))` gives the point on the surface under a pixel: matched between two
  cameras' pictures where the surface has texture, else on the table top - the Spot says which.
  For a point on a thin flat object, give `z=` the table height plus its thickness (each
  centimetre too high moves a head-camera point 0.5-0.8 cm toward the robot). `mm per pixel` is
  how far a one-pixel slip moves the point. With `z=0.80` it is where the pixel's ray meets the
  plane z = 0.80 (use it when you know the height: a rim, a slot, the table at 0.765).
  With `pair=(cam2, (x2, y2))` - the same point seen in a second camera - it triangulates and
  reports how far apart the two rays pass: more than about 5 mm means the two pixels are not the
  same point.
- `robot.image(cam)` gives the raw picture for your own analysis (colours, cv2).
