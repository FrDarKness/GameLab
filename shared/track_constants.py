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

# These same named centers drive server lap progress and the client minimap.
RACE_START_CENTER = (0.0, 0.0)
# These centers were sampled from the actual Map.glb road mesh in Panda world XY.
# Keep the order as the car follows the lap from the start through the bends
# and lower-left section before returning along the long diagonal.
TRACK_ROUTE_CHECKPOINTS: tuple[tuple[str, float, float], ...] = (
    ("northwest_bend", -1092.5, -500.0),
    ("left_bend_exit", -1100.0, -650.0),
    ("southwest_lower_turn", -1365.0, -3602.0),
    ("lower_diagonal", -662.5, -3000.0),
    ("upper_diagonal", 342.5, -1000.0),
)
# 60 world units covers the road width at these centers and tolerates small drift.
TRACK_CHECKPOINT_RADIUS = 60.0

# The server and local car use the same stronger coasting drag after leaving asphalt.
OFF_TRACK_FRICTION = 26.0

# Shared thermal tuning keeps the local and authoritative car simulations aligned.
ENGINE_HEAT_BASE_RATE = 0.20
ENGINE_HEAT_SPEED_RATE = 1.6
ENGINE_NITRO_HEAT_RATE = 14.0
ENGINE_COOLING_ON_RATE = 5.0
ENGINE_COOLING_OFF_RATE = 6.5
