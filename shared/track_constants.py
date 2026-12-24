"""World-space heights shared by the client and authoritative server."""

# Map.glb is already flat in Panda3D's XY plane, at this scaled world height.
TRACK_SURFACE_Z = 2.0

# The first straight crosses the origin and runs toward negative X. Start just
# before the start line, centered in one lane, for both solo and online play.
CAR_SPAWN_X = 15.0
CAR_SPAWN_Y = -5.0
CAR_SPAWN_HEADING = 90.0

# Car.glb is already upright in Panda coordinates; its lowest point is
# 0.005383 below its root. This places the tires on the map's Z=2 surface.
CAR_ROOT_GROUND_OFFSET = 0.005383
CAR_SPAWN_Z = TRACK_SURFACE_Z + CAR_ROOT_GROUND_OFFSET
