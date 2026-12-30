# Track A interface contract (all agents follow; edit only your own files)

Coordinates: table playing area **254 × 127 table units**, origin top-left, x right, y down.
`BALL_R = 3.800475`, `POCKET_R = 8.0`, cushion normal restitution `0.79`.
Pockets: `{"TL": (0,0), "TM": (127,0), "TR": (254,0), "BL": (0,127), "BM": (127,127), "BR": (254,127)}`.
Angles in degrees; `0 = +x`, positive toward `+y`; normalize to `(-180, 180]`.

## Files / owners
| File | Owner agent |
|---|---|
| `tracka/__init__.py`, `tracka/geometry.py`, `tracka/tests/test_geometry.py` | geometry |
| `tracka/detect.py`, `tracka/calibrate.py`, `tracka/synth.py`, `tracka/tests/test_detect.py` | vision |
| `tracka/capture.py`, `tracka/overlay.py`, `tracka/config.py`, `tracka/main.py`, `tracka/tools/latency_probe.py`, `tracka/README.md` | app |

Stack: Python 3.13, numpy, scipy, opencv (`cv2`), stdlib only. Tests are `unittest` runnable with `python -m unittest discover -s tracka/tests -t .`.

## `tracka/geometry.py` (geometry)
```python
TABLE_W = 254.0; TABLE_H = 127.0; BALL_R = 3.800475; POCKET_R = 8.0
POCKETS: dict[str, tuple[float, float]]
CUSHION_RESTITUTION = 0.79

@dataclass(frozen=True)
class Vec2: x: float; y: float

@dataclass(frozen=True)
class Ball: number: int; x: float; y: float   # 0 = cue, 1..15

@dataclass(frozen=True)
class Shot:
    kind: str                 # "direct" | "bank" | "none"
    target: int               # ball number
    pocket: str               # key in POCKETS, "" for none
    heading_deg: float        # cue heading
    cut_deg: float            # 0 = straight; 90 = perpendicular
    power_hint: float         # 0..1
    ghost: tuple[float, float] | None
    cue_path: tuple[tuple[float, float], ...]
    object_path: tuple[tuple[float, float], ...]
    score: float              # 0..1, higher better; 0 for invalid
    reason: str               # "" valid, else refusal key

def legal_targets(balls: Sequence[Ball], group: str | None, potted: Sequence[int] = ()) -> set[int]
    # group: None = open table, "solids" (1-7), "stripes" (9-15), "eight". Returns legal ball numbers (excludes cue).
def aim_ray(cue_xy, balls, max_rails: int = 2, step: float = 0.25) -> list[tuple[float, float]]
    # polyline of cue-ball centres from cue_xy; reflects off cushions; stops when hitting another ball (adds contact point).
def solve_direct(cue_xy, target_xy, pocket_key: str, blockers: Sequence[tuple[float, float]] = ()) -> Shot
def solve_bank(cue_xy, target_xy, pocket_key: str, rails: int = 1, blockers=()) -> Shot
def solve_best(cue_xy, balls: Sequence[Ball], legal: set[int] | None = None, max_cut_deg: float = 80.0) -> Shot | None
```
Refusal keys (lowercase snake): `cue_not_found`, `target_not_found`, `cut_not_forward`, `cut_too_steep`, `cue_path_blocked`, `object_path_blocked`, `ghost_outside_table`, `scratch_risk`, `no_solution`, `cue_path_blocked_after_contact`.
Geometry rules: ball centres stay within `[BALL_R, W-BALL_R] × [BALL_R, H-BALL_R]`; a pocket is made when the object-ball centre reaches within `POCKET_R` of a pocket point; ghost ball = contact position of cue centre (distance `2*BALL_R` from target centre along the contact normal); cut angle = angle between cue travel dir and object travel dir to pocket. Blockers check swept corridor of radius `BALL_R` (conservative, use radius `BALL_R * 0.98` to avoid float jitter). A direct shot scratch is flagged when the cue's post-contact direction (tangent line) points at a pocket within `POCKET_R`.

## `tracka/calibrate.py` (vision)
```python
@dataclass
class Calibration:
    quad: np.ndarray        # (4,2) float32 image px, order TL, TR, BR, BL
    H: np.ndarray           # (3,3) image px -> table units
    inv_H: np.ndarray       # (3,3) table units -> image px
    width: int; height: int
def manual_calibration(quad, width, height) -> Calibration
def calibrate_table(frame_bgr) -> Calibration | None      # felt mask + largest 4-gon; None on failure
def image_to_table(cal: Calibration, pts) -> np.ndarray    # (N,2) table units
def table_to_image(cal: Calibration, pts) -> np.ndarray    # (N,2) image px
```

## `tracka/detect.py` (vision)
```python
@dataclass
class DetectedBall:
    cx: float; cy: float; r: float     # image px
    number: int                        # 0 cue, 1..15, -1 unknown
    solid: bool | None                 # None if unknown
    conf: float

def detect_balls(frame_bgr, debug: bool = False) -> list[DetectedBall]
```
Rule: must work on synthetic frames from `synth.py`; ignore pockets/felt; cue = whitest large blob low saturation; 8 = darkest; stripes distinguished by white-band fraction. Number OCR optional (`-1` acceptable).
`tracka/synth.py`: `SYNTH_QUAD` (4,2 image px TL,TR,BR,BL), `render_frame(balls=[(number, x, y), ...], size=(1920,1080), quad=None, seed=0)` -> BGR frame in table units incl. felt, cushions, 6 pockets, balls (colored, stripe bands, cue white, 8 black, cue guideline optional `with_guideline=True`), `demo_rack()` -> list of `(number,x,y)`.

## `tracka/capture.py`, `overlay.py`, `config.py`, `main.py`, `tools/latency_probe.py` (app)
```python
# capture.py
class FrameSource(ABC):
    name: str; fps: float
    def open(self) -> None; def read(self) -> tuple[bool, np.ndarray | None]; def close(self) -> None
class FileSource(path, loop=True)      # cv2.VideoCapture
class UvcSource(index=0, width=1920, height=1080, fps=60)   # cv2.CAP_DSHOW + MJPG
def open_source(spec: str) -> FrameSource   # "file:<path>" | "dshow:<idx>" | "<path>"
# overlay.py
def draw_overlay(frame_bgr, cal, balls: list[DetectedBall], shot, ray: list[tuple[float,float]]) -> np.ndarray
    # returns a copy with: aim ray, ghost ball, target line, pocket ring, solver label
class Overlay:  # Win32 click-through layered window (WS_EX_LAYERED|WS_EX_TOPMOST|WS_EX_TRANSPARENT) scaled view, cv2.imshow fallback when win32 fails or --no-win32
    def __init__(self, title="Pool Assistant", width=1280, height=720, win32=True): ...
    def show(self, frame_bgr) -> None; def close(self) -> None
# config.py
@dataclass Config: source: str; show: bool = True; win32: bool = True; max_frames: int = 0; stats_json: str = ""; calib_quad: str = ""; debug: bool = False
# main.py  (python -m tracka.main --source file:clip.mp4 [--headless] [--max-frames N] [--stats out.json] [--save out.mp4])
stages timed: capture, calibrate, detect, solve, draw -> printed summary + optional JSON; headless runs pipeline without Overlay.
# tools/latency_probe.py: prints per-stage mean/p95 ms over N frames from a source.
```
Track A is display-only: never interacts with the phone; overlay is on the PC only.
