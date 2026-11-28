"""The editable format shared by the MCP and the standalone viewer."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


Slug = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,47}$")]
Revision = Annotated[str, Field(pattern=r"^[0-9a-f]{12}$")]
Coordinate = Annotated[float, Field(ge=-10_000, le=10_000)]
GroundPosition = tuple[Coordinate, Coordinate]
PathTarget = Annotated[str, Field(pattern=r"^(?:(?:object|camera):)?[a-z0-9][a-z0-9_-]{0,47}$")]
Position = tuple[Coordinate, Coordinate, Coordinate]
ScaleAxis = Annotated[float, Field(gt=0, le=1_000)]
Color = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
SourceFrame = Annotated[float, Field(ge=1, le=7_200)]
Angle = Annotated[float, Field(ge=-3_600, le=3_600)]
Lens = Annotated[float, Field(ge=8, le=250)]
UnitInterval = Annotated[float, Field(ge=0, le=1)]
FocusDistance = Annotated[float, Field(ge=0, le=210)]
Width = Annotated[int, Field(ge=160, le=3_840, multiple_of=2, strict=True)]
Height = Annotated[int, Field(ge=90, le=2_160, multiple_of=2, strict=True)]
Preset = Literal["studio", "urban_street", "coastal_village"]
Lighting = Literal["clay", "golden_hour", "overcast", "cinematic"]
AppearanceMode = Literal["clay", "color"]
InsertionAppearance = Literal["ask", "clay", "color"]
Interpolation = Literal["linear", "smooth"]
VehicleVariant = Literal["sedan", "taxi", "utility", "flatbed", "amber"]
Kind = Literal[
    "cube", "sphere", "cylinder", "cone", "tree", "rock", "house",
    "water", "ground", "pillar", "car", "motorcycle", "bus", "truck", "scaffolding", "mesh", "actor",
]


class SceneData(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


def validate_keyframes(keyframes: list) -> None:
    previous = 1
    for keyframe in keyframes:
        if keyframe.frame <= previous:
            raise ValueError("Os keyframes devem estar em ordem crescente após o quadro inicial 1.")
        previous = keyframe.frame


class ObjectKeyframe(SceneData):
    frame: SourceFrame
    location: Position
    rotation_z: Angle = 0
    pitch: Angle | None = None
    roll: Angle | None = None


class BodyKun(SceneData):
    model: Literal["male", "female"] = "male"
    color: Color | None = None


class MeshPart(SceneData):
    vertices: list[Position] = Field(min_length=3, max_length=512)
    faces: list[list[Annotated[int, Field(ge=0, strict=True)]]] = Field(min_length=1, max_length=512)
    color: Color | None = None
    roughness: UnitInterval = 0.78
    metalness: UnitInterval = 0
    emissive: Color | None = None
    emissive_strength: Annotated[float, Field(ge=0, le=4)] = 0

    @model_validator(mode="after")
    def usable_faces(self):
        for face in self.faces:
            if not 3 <= len(face) <= 16 or len(face) != len(set(face)) or max(face) >= len(self.vertices):
                raise ValueError("Cada face exige de 3 a 16 índices distintos de vértices da peça.")
        return self


class SceneObject(SceneData):
    id: Slug
    kind: Kind
    location: Position = (0, 0, 0)
    scale: tuple[ScaleAxis, ScaleAxis, ScaleAxis] = (1, 1, 1)
    rotation_z: Angle = 0
    pitch: Angle = 0
    roll: Angle = 0
    color: Color | None = None
    appearance: AppearanceMode | None = Field(None, description="Clay ou Color escolhido explicitamente pelo usuário para este item. null segue a cena; num item novo com regra ask, aguarde a resposta. Não deduza a escolha do campo color criado pelo modelo.")
    variant: VehicleVariant | None = None
    rider: BodyKun | None = None
    actor: BodyKun | None = None
    parts: list[MeshPart] = Field(default_factory=list, max_length=24)
    interpolation: Interpolation = "linear"
    keyframes: list[ObjectKeyframe] = Field(default_factory=list, max_length=240)

    @model_validator(mode="after")
    def ordered_keyframes(self):
        validate_keyframes(self.keyframes)
        if self.rider and self.kind != "motorcycle":
            raise ValueError("O piloto Body-kun deve estar em um objeto motorcycle.")
        if self.actor and self.kind != "actor":
            raise ValueError("Configure a anatomia do Body-kun em um objeto actor.")
        if (self.kind == "actor" or self.rider) and len(set(self.scale)) != 1:
            raise ValueError("Use escala uniforme para preservar a anatomia do Body-kun.")
        if (self.kind == "mesh") != bool(self.parts):
            raise ValueError("Liste as peças em parts apenas em objetos do tipo mesh.")
        variants = {"car": {"sedan", "taxi", "utility"}, "truck": {"flatbed"}, "motorcycle": {"amber"}}
        if self.variant and self.variant not in variants.get(self.kind, set()):
            raise ValueError("A variante indicada não pertence a esse veículo.")
        return self


class CameraKeyframe(SceneData):
    frame: SourceFrame
    location: Position
    target: Position
    lens: Lens | None = None
    roll: Angle | None = None
    focus_distance: FocusDistance | None = None
    depth_of_field: UnitInterval | None = None

    @model_validator(mode="after")
    def usable_view(self):
        if self.location == self.target:
            raise ValueError("A câmera precisa de uma posição diferente do ponto de mira.")
        return self


class Camera(SceneData):
    location: Position
    target: Position
    lens: Lens = 32
    roll: Angle = 0
    focus_distance: FocusDistance = 0
    depth_of_field: UnitInterval = 0
    interpolation: Interpolation = "linear"
    keyframes: list[CameraKeyframe] = Field(default_factory=list, max_length=240)

    @model_validator(mode="after")
    def usable_view(self):
        validate_keyframes(self.keyframes)
        if self.location == self.target:
            raise ValueError("A câmera precisa de uma posição diferente do ponto de mira.")
        return self


class NamedCamera(Camera):
    id: Slug
    name: Annotated[str, Field(min_length=1, max_length=80)]


class SpeedWindow(SceneData):
    start: Annotated[float, Field(ge=0)]
    end: Annotated[float, Field(gt=0)]
    rate: Annotated[float, Field(ge=0, le=4)]


class Animation(SceneData):
    frames: Annotated[int, Field(ge=1, le=1_800, strict=True)] = 120
    fps: Annotated[int, Field(ge=1, le=60, strict=True)] = 24
    camera_orbit: Angle = 0
    speed_windows: list[SpeedWindow] = Field(default_factory=list, max_length=60)

    @model_validator(mode="after")
    def ordered_windows(self):
        previous_end = 0
        duration = self.frames / self.fps
        for window in self.speed_windows:
            if window.start < previous_end or not window.start < window.end <= duration:
                raise ValueError("As janelas de velocidade devem estar em ordem, sem sobreposição e dentro da duração.")
            previous_end = window.end
        return self


class Palette(SceneData):
    terrain: Color | None = None
    foliage: Color | None = None
    accent: Color | None = None
    water: Color | None = None


class GroundKeyframe(SceneData):
    frame: SourceFrame
    position: GroundPosition


class GroundPath(SceneData):
    """XY on the floor, timed in source frames just like the other animation tracks."""

    keyframes: list[GroundKeyframe] = Field(min_length=2, max_length=128)

    @model_validator(mode="after")
    def has_travel(self):
        for previous, following in zip(self.keyframes, self.keyframes[1:]):
            if previous.frame >= following.frame or previous.position == following.position:
                raise ValueError("Use pontos consecutivos distintos, em quadros-fonte crescentes.")
        return self


def object_path_key(object_id: str) -> str:
    return "object:camera" if object_id == "camera" else object_id


class SceneSpec(SceneData):
    name: Slug
    seed: Annotated[int, Field(ge=0, le=4_294_967_295, strict=True)] = 1
    preset: Preset = "studio"
    width: Width = 960
    height: Height = 540
    lighting: Lighting = "clay"
    appearance: AppearanceMode = Field("color", description="Aparência base da cena, independente da iluminação; itens podem manter exceções Clay/Color.")
    insertion_appearance: InsertionAppearance = Field("ask", description="ask pergunta Clay/Color ao inserir cada item. Use clay ou color somente quando o usuário definir uma regra para as próximas inserções.")
    animation: Animation = Field(default_factory=Animation)
    camera: Camera | None = None
    cameras: list[NamedCamera] = Field(default_factory=list, max_length=15)
    active_camera: Slug | None = None
    palette: Palette = Field(default_factory=Palette)
    objects: list[SceneObject] = Field(default_factory=list, max_length=250)
    ground_paths: dict[PathTarget, GroundPath] = Field(default_factory=dict)

    @model_validator(mode="after")
    def unique_objects(self):
        camera_ids = {camera.id for camera in self.cameras}
        if len(camera_ids) != len(self.cameras):
            raise ValueError("Cada câmera adicional precisa de um ID único.")
        if self.active_camera is not None and self.active_camera not in camera_ids:
            raise ValueError("A câmera ativa precisa existir em cameras. Use null para a câmera principal.")
        if len({obj.id for obj in self.objects}) != len(self.objects):
            raise ValueError("Cada objeto precisa de um id único na cena.")
        if sum(len(part.vertices) for obj in self.objects for part in obj.parts) > 16_000:
            raise ValueError("Use até 16.000 vértices somando todas as malhas autorais da cena.")
        targets = {"camera", *(object_path_key(obj.id) for obj in self.objects)}
        targets.update(f"camera:{camera.id}" for camera in getattr(self, "cameras", []))
        if self.ground_paths.keys() - targets:
            raise ValueError("A trajetória precisa pertencer a uma câmera ou objeto da cena.")
        return self


class SceneChanges(SceneData):
    name: Slug | None = None
    seed: Annotated[int, Field(ge=0, le=4_294_967_295, strict=True)] | None = None
    preset: Preset | None = None
    width: Width | None = None
    height: Height | None = None
    lighting: Lighting | None = None
    appearance: AppearanceMode | None = Field(None, description="Aparência base escolhida para a cena; preserva as exceções dos itens.")
    insertion_appearance: InsertionAppearance | None = Field(None, description="Regra futura escolhida pelo usuário: ask pergunta a cada inserção; clay/color aplicam a escolha persistente.")
    animation: Animation | None = None
    camera: Camera | None = None
    cameras: list[NamedCamera] | None = Field(default=None, max_length=15)
    active_camera: Slug | None = None
    palette: Palette | None = None
    objects: list[SceneObject] | None = Field(default=None, max_length=250)
    ground_paths: dict[PathTarget, GroundPath] | None = None


class ObjectChanges(SceneData):
    id: Slug
    kind: Kind | None = None
    location: Position | None = None
    scale: tuple[ScaleAxis, ScaleAxis, ScaleAxis] | None = None
    rotation_z: Angle | None = None
    pitch: Angle | None = None
    roll: Angle | None = None
    color: Color | None = None
    appearance: AppearanceMode | None = Field(None, description="Clay ou Color escolhido pelo usuário. null explícito faz o item seguir a cena; ausência mantém a escolha existente.")
    variant: VehicleVariant | None = None
    rider: BodyKun | None = None
    actor: BodyKun | None = None
    parts: list[MeshPart] | None = Field(default=None, max_length=24)
    interpolation: Interpolation | None = None
    keyframes: list[ObjectKeyframe] | None = Field(default=None, max_length=240)
