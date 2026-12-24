"""World-space heights shared by the client and authoritative server."""

# The transformed flat Map.glb surface is at this Panda3D world-space height.
TRACK_SURFACE_Z = -2.0

# Car.glb's local minimum Z is -1.1387676; raise its root so the wheels touch
# the surface instead of placing the model origin directly on the asphalt.
CAR_ROOT_GROUND_OFFSET = 1.1387676
CAR_SPAWN_Z = TRACK_SURFACE_Z + CAR_ROOT_GROUND_OFFSET
