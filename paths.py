"""Bake a ground-plane stroke into a timed XY track without rewriting the original pose."""

from math import dist
from typing import Annotated

from pydantic import Field

from scene_spec import Animation, GroundKeyframe, GroundPath, GroundPosition, SceneSpec, object_path_key


Stroke = Annotated[list[GroundPosition], Field(min_length=2, max_length=128)]
ScreenFrame = Annotated[int, Field(ge=1, le=1800, strict=True)]


def source_frame(frame: int, animation: Animation) -> float:
    """Match the screen-to-source clock used in web/scene.js."""
    seconds = (frame - 1) / animation.fps
    elapsed = sum(
        max(0, min(seconds, window.end) - window.start) * (window.rate - 1)
        for window in animation.speed_windows
    )
    return max(1.0, frame + animation.fps * elapsed)


def draw_ground_path(
    scene: SceneSpec, target: str, points: Stroke, start_frame: int = 1, end_frame: int | None = None,
) -> tuple[str, GroundPath]:
    if target.startswith("object:"):
        target = object_path_key(target.removeprefix("object:"))
    if target.startswith("camera:"):
        camera_id = target.removeprefix("camera:")
        if not any(camera.id == camera_id for camera in getattr(scene, "cameras", [])):
            raise ValueError("A câmera do percurso não existe nesta revisão.")
    elif target != "camera" and not any(object_path_key(obj.id) == target for obj in scene.objects):
        raise ValueError("O objeto do percurso não existe nesta revisão.")

    end_frame = scene.animation.frames if end_frame is None else end_frame
    if not 1 <= start_frame < end_frame <= scene.animation.frames:
        raise ValueError("O percurso precisa de dois ou mais quadros dentro da duração da cena.")
    first = source_frame(start_frame, scene.animation)
    last = source_frame(end_frame, scene.animation)
    if last - first < 1e-8:
        raise ValueError("O relógio da animação está parado nesse intervalo. Escolha um trecho com movimento.")

    positions = []
    distances = []
    length = 0.0
    for point in points:
        if positions:
            segment = dist(positions[-1], point)
            if segment < 1e-7:
                continue
            length += segment
        positions.append(point)
        distances.append(length)
    if length == 0:
        raise ValueError("Desenhe ao menos dois pontos diferentes no chão.")
    keys = [
        GroundKeyframe(frame=first + distance / length * (last - first), position=point)
        for distance, point in zip(distances, positions)
    ]
    return target, GroundPath(keyframes=keys)
