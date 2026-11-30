"""The editable format shared by the MCP and the standalone viewer."""

import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from architecture_spec import ArchitectureRecord
from crowd_spec import CrowdRecord
from choreography_spec import Articulation, ChoreographyRecord


Slug = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,47}$")]
Revision = Annotated[str, Field(pattern=r"^[0-9a-f]{12}$")]
Coordinate = Annotated[float, Field(ge=-10_000, le=10_000)]
# Camera cues on a route anchor: degrees relative to the route direction, and a height (Y) correction in metres.
LookYaw = Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]
LookPitch = Annotated[float, Field(ge=-80, le=80, allow_inf_nan=False)]
HeightOffset = Annotated[float, Field(ge=-500, le=500, allow_inf_nan=False)]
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
PathInterpolation = Literal["linear", "bezier"]
NodeMode = Literal["smooth", "corner"]
PathAim = Literal["keep", "path"]
VehicleVariant = Literal["sedan", "taxi", "utility", "flatbed", "amber"]
Kind = Literal[
    "cube", "sphere", "cylinder", "cone", "tree", "rock", "house",
    "water", "ground", "pillar", "car", "motorcycle", "bus", "truck", "scaffolding", "mesh", "actor", "library_vehicle",
]
UNIVERSAL_MOTIONS = frozenset(json.loads(
    (Path(__file__).resolve().parent / "web" / "assets" / "universal-motions.json").read_text()))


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


class SeatedAction(SceneData):
    prop: Slug
    turn_start: Annotated[float, Field(ge=0, description="Segundos no relógio da ação, antes das rampas de slow motion.")]
    aim_at: Annotated[float, Field(gt=0)]
    shot_at: Annotated[float, Field(gt=0)]
    recover_at: Annotated[float, Field(gt=0)]
    end: Annotated[float, Field(gt=0)]

    @model_validator(mode="after")
    def ordered_action(self):
        if not self.turn_start < self.aim_at < self.shot_at < self.recover_at < self.end:
            raise ValueError("Ordene preparação, mira, disparo e retorno da atuação sentada.")
        return self


class BodyKun(SceneData):
    model: Literal["male", "female", "universal_male", "universal_female"] = "male"
    color: Color | None = None
    gait: Literal["walk", "run"] = Field("walk", exclude_if=lambda value: value == "walk")
    motion: Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")] | None = Field(None, exclude_if=lambda value: value is None)
    pose: Literal["standing", "seated", "driving"] = Field("standing", exclude_if=lambda value: value == "standing")
    seated_action: SeatedAction | None = Field(None, exclude_if=lambda value: value is None)


class Vegetation(SceneData):
    species: Literal["broadleaf", "conifer", "palm"] = "broadleaf"
    seed: Annotated[int, Field(ge=0, le=4294967295, strict=True)] = 1
    height: Annotated[float, Field(ge=1, le=24)] = 5
    crown_width: Annotated[float, Field(ge=.5, le=20)] = 3.4
    trunk_radius: Annotated[float, Field(ge=.03, le=1)] = .14

    @model_validator(mode="after")
    def proportions(self):
        low,high={"broadleaf":(.3,1.6),"conifer":(.2,.85),"palm":(.3,1.25)}[self.species]
        if not self.height*low <= self.crown_width <= self.height*high:
            raise ValueError(f"A largura de copa em {self.species} deve ficar entre {low:.0%} e {high:.0%} da altura; modele outra família de forma autoral.")
        if not self.height*.008 <= self.trunk_radius <= min(self.height*.10,self.crown_width*.15):
            raise ValueError("O tronco está desproporcional à altura ou à copa.")
        return self


class MeshPart(SceneData):
    depth_role: Literal["surface", "glass"] = Field("surface", exclude_if=lambda value: value == "surface")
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
    library_asset: str | None = Field(None, exclude_if=lambda value: value is None)
    rider: BodyKun | None = None
    actor: BodyKun | None = None
    vegetation: Vegetation | None = Field(None, exclude_if=lambda value: value is None)
    articulations: list[Articulation] = Field(default_factory=list, max_length=16, exclude_if=lambda value: not value)
    parts: list[MeshPart] = Field(default_factory=list, max_length=24)
    interpolation: Interpolation = "linear"
    keyframes: list[ObjectKeyframe] = Field(default_factory=list, max_length=240)

    @model_validator(mode="after")
    def ordered_keyframes(self):
        validate_keyframes(self.keyframes)
        if self.rider and self.kind != "motorcycle":
            raise ValueError("O piloto Body-kun deve estar em um objeto motorcycle.")
        if self.rider and self.rider.model.startswith("universal_"):
            raise ValueError("Personagens universais ainda não têm encaixe validado para a motocicleta.")
        if self.rider and self.rider.motion:
            raise ValueError("Movimentos Pro ainda não têm encaixe validado para o piloto da motocicleta.")
        if self.actor and self.actor.seated_action and self.actor.pose != "seated":
            raise ValueError("A atuação com adereço exige um ator sentado.")
        if self.actor and self.actor.seated_action and self.actor.model.startswith("universal_"):
            raise ValueError("A atuação com adereço ainda exige o rig Body-kun original.")
        if self.actor and self.actor.motion and self.actor.seated_action:
            raise ValueError("Use a atuação sentada com adereço ou um movimento Pro, não ambos no mesmo ator.")
        if self.actor and self.actor.motion and self.actor.motion not in UNIVERSAL_MOTIONS:
            raise ValueError("Movimento ainda não incluído no MCP; consulte list_low_poly_character_motions.")
        if self.actor and self.kind != "actor":
            raise ValueError("Configure a anatomia do Body-kun em um objeto actor.")
        if self.vegetation and (self.kind != "tree" or len(set(self.scale)) != 1):
            raise ValueError("Use vegetation só em kind=tree com escala uniforme, preservando tronco e copa.")
        if (self.kind == "actor" or self.rider) and len(set(self.scale)) != 1:
            raise ValueError("Use escala uniforme para preservar a anatomia do Body-kun.")
        if (self.kind == "mesh") != bool(self.parts):
            raise ValueError("Liste as peças em parts apenas em objetos do tipo mesh.")
        if self.kind == "library_vehicle":
            if not self.library_asset or not self.library_asset.startswith("vehicle:") or len(self.library_asset) > 110:
                raise ValueError("Informe library_asset com um ID vehicle: do catálogo local.")
            if len(set(self.scale)) != 1:
                raise ValueError("Use escala uniforme para preservar as proporções do veículo da biblioteca.")
        elif self.library_asset:
            raise ValueError("library_asset só é aceito em kind=library_vehicle.")
        if self.articulations:
            indices=[i for joint in self.articulations for i in joint.parts]
            if self.kind!="mesh" or max(indices)>=len(self.parts) or len(set(indices))!=len(indices):
                raise ValueError("Juntas exigem peças existentes de uma malha; cada peça pertence a uma única junta.")
            if len({j.id for j in self.articulations})!=len(self.articulations):
                raise ValueError("Cada junta exige um ID distinto.")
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
    # Bézier handles, absolute XY in metres (only with interpolation="bezier"). Segment i runs from position[i]
    # through handle_out[i] and handle_in[i + 1] to position[i + 1]; a missing handle lies on the straight line,
    # one third along the segment (see web/ground-path.js).
    # Omitted from scene.json when empty, so linear paths are written exactly as before Bézier existed.
    handle_in: GroundPosition | None = Field(None, exclude_if=lambda value: value is None)
    handle_out: GroundPosition | None = Field(None, exclude_if=lambda value: value is None)
    node_mode: NodeMode | None = Field(None, exclude_if=lambda value: value is None,
                                       description="smooth mantém as alças alinhadas; corner permite quina.")
    # Camera-only look offsets at this anchor. They are interpolated between anchors and added to the path-wide
    # aim_yaw/aim_pitch. Keeping them on the timed keyframe makes position and directed view one reversible cue.
    look_yaw: LookYaw = Field(0, exclude_if=lambda value: value == 0,
                              description="Giro local da câmera neste ponto, em graus, somado a aim_yaw (exige aim=path).")
    look_pitch: LookPitch = Field(0, exclude_if=lambda value: value == 0,
                                  description="Inclinação local neste ponto, em graus, somada a aim_pitch (exige aim=path).")
    height_offset: HeightOffset = Field(0, exclude_if=lambda value: value == 0,
                                        description="Correção de altura Y da câmera neste ponto, em metros, somada à "
                                                    "altura autoral. Positivo sobe, negativo desce. Vale nos dois modos de olhar.")


class GroundPath(SceneData):
    """XY on the floor, timed in source frames just like the other animation tracks."""

    interpolation: PathInterpolation = Field("linear", exclude_if=lambda value: value == "linear")
    keyframes: list[GroundKeyframe] = Field(min_length=2, max_length=128)
    # Cameras only. keep: the camera keeps its directed view while it travels (the original behaviour).
    # path: it turns to look along the route (its tangent), turned by aim_yaw and tilted by aim_pitch, in degrees.
    aim: PathAim = Field("keep", exclude_if=lambda value: value == "keep")
    aim_yaw: Annotated[float, Field(ge=-180, le=180)] = Field(0, exclude_if=lambda value: value == 0)
    aim_pitch: Annotated[float, Field(ge=-80, le=80)] = Field(0, exclude_if=lambda value: value == 0)

    @model_validator(mode="after")
    def has_travel(self):
        for previous, following in zip(self.keyframes, self.keyframes[1:]):
            if previous.frame >= following.frame or previous.position == following.position:
                raise ValueError("Use pontos consecutivos distintos, em quadros-fonte crescentes.")
        if self.interpolation == "linear" and any(
            key.handle_in is not None or key.handle_out is not None or key.node_mode is not None for key in self.keyframes
        ):
            raise ValueError("Alças e modo de ponto só valem em trajetórias interpolation=bezier.")
        if self.interpolation == "bezier":
            for key in self.keyframes[1:-1]:
                if key.node_mode != "smooth" or key.handle_in is None or key.handle_out is None:
                    continue
                incoming = (key.handle_in[0] - key.position[0], key.handle_in[1] - key.position[1])
                outgoing = (key.handle_out[0] - key.position[0], key.handle_out[1] - key.position[1])
                product = (incoming[0] ** 2 + incoming[1] ** 2) ** .5 * (outgoing[0] ** 2 + outgoing[1] ** 2) ** .5
                cross = incoming[0] * outgoing[1] - incoming[1] * outgoing[0]
                dot = incoming[0] * outgoing[0] + incoming[1] * outgoing[1]
                if product < 1e-12 or abs(cross) > product * 1e-6 or dot >= 0:
                    raise ValueError("Um ponto smooth precisa de alças alinhadas em lados opostos. Use corner para criar uma quina.")
        directed_keys = any(key.look_yaw or key.look_pitch for key in self.keyframes)
        if self.aim == "keep" and (self.aim_yaw or self.aim_pitch or directed_keys):
            raise ValueError("Giro e inclinação do olhar, gerais ou por ponto, só valem com aim=path.")
        return self


def object_path_key(object_id: str) -> str:
    return "object:camera" if object_id == "camera" else object_id


class DepthSettings(SceneData):
    near: Annotated[float, Field(ge=.06, lt=210)] = .06
    far: Annotated[float, Field(gt=.06, le=210)] = 210
    invert: Annotated[bool, Field(strict=True)] = False
    glass: Literal["surface", "ignore"] = "surface"

    @model_validator(mode="after")
    def usable_range(self):
        if self.near>=self.far:raise ValueError("A profundidade exige perto < longe, dentro de 0,06–210 m da câmera.")
        return self


class SceneSpec(SceneData):
    name: Slug
    seed: Annotated[int, Field(ge=0, le=4_294_967_295, strict=True)] = 1
    preset: Preset = "studio"
    width: Width = 960
    height: Height = 540
    lighting: Lighting = "clay"
    sky_color: Color | None = None
    fog_density: Annotated[float, Field(ge=0, le=0.05)] | None = None
    appearance: AppearanceMode = Field("color", description="Aparência base da cena, independente da iluminação; itens podem manter exceções Clay/Color.")
    insertion_appearance: InsertionAppearance = Field("ask", description="ask pergunta Clay/Color ao inserir cada item. Use clay ou color somente quando o usuário definir uma regra para as próximas inserções.")
    animation: Animation = Field(default_factory=Animation)
    camera: Camera | None = None
    cameras: list[NamedCamera] = Field(default_factory=list, max_length=15)
    active_camera: Slug | None = None
    palette: Palette = Field(default_factory=Palette)
    objects: list[SceneObject] = Field(default_factory=list, max_length=250)
    ground_paths: dict[PathTarget, GroundPath] = Field(default_factory=dict)
    architecture: ArchitectureRecord | None = Field(None, exclude_if=lambda value: value is None)
    crowds: dict[Slug, CrowdRecord] = Field(default_factory=dict, exclude_if=lambda value: not value, max_length=8)
    choreography: ChoreographyRecord | None = Field(None, exclude_if=lambda value: value is None)
    depth: "DepthSettings | None" = Field(None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def unique_objects(self):
        camera_ids = {camera.id for camera in self.cameras}
        if len(camera_ids) != len(self.cameras):
            raise ValueError("Cada câmera adicional precisa de um ID único.")
        if self.active_camera is not None and self.active_camera not in camera_ids:
            raise ValueError("A câmera ativa precisa existir em cameras. Use null para a câmera principal.")
        if len({obj.id for obj in self.objects}) != len(self.objects):
            raise ValueError("Cada objeto precisa de um id único na cena.")
        if sum(len(part.vertices) for obj in self.objects for part in obj.parts) > 64_000:
            raise ValueError("Use até 64.000 vértices somando todas as malhas autorais da cena.")
        objects_by_id = {obj.id: obj for obj in self.objects}
        attached_props = set()
        for obj in self.objects:
            action = obj.actor.seated_action if obj.actor else None
            if action:
                prop = objects_by_id.get(action.prop)
                if prop is None or prop.kind != "mesh" or action.prop in attached_props:
                    raise ValueError("A atuação exige um adereço mesh existente e exclusivo para o ator.")
                attached_props.add(action.prop)
        targets = {"camera", *(object_path_key(obj.id) for obj in self.objects)}
        targets.update(f"camera:{camera.id}" for camera in getattr(self, "cameras", []))
        if self.ground_paths.keys() - targets:
            raise ValueError("A trajetória precisa pertencer a uma câmera ou objeto da cena.")
        if any(path.aim != "keep" and not (key == "camera" or key.startswith("camera:")) for key, path in self.ground_paths.items()):
            raise ValueError("Olhar para o trajeto vale só para câmeras; objetos mantêm a orientação dirigida.")
        if any(
            not (key == "camera" or key.startswith("camera:"))
            and any(point.look_yaw or point.look_pitch or point.height_offset for point in path.keyframes)
            for key, path in self.ground_paths.items()
        ):
            raise ValueError("Pontos de câmera (giro, inclinação e altura Y por ponto) valem só para câmeras.")
        return self


class SceneChanges(SceneData):
    name: Slug | None = None
    seed: Annotated[int, Field(ge=0, le=4_294_967_295, strict=True)] | None = None
    preset: Preset | None = None
    width: Width | None = None
    height: Height | None = None
    lighting: Lighting | None = None
    sky_color: Color | None = None
    fog_density: Annotated[float, Field(ge=0, le=0.05)] | None = None
    appearance: AppearanceMode | None = Field(None, description="Aparência base escolhida para a cena; preserva as exceções dos itens.")
    insertion_appearance: InsertionAppearance | None = Field(None, description="Regra futura escolhida pelo usuário: ask pergunta a cada inserção; clay/color aplicam a escolha persistente.")
    animation: Animation | None = None
    camera: Camera | None = None
    cameras: list[NamedCamera] | None = Field(default=None, max_length=15)
    active_camera: Slug | None = None
    palette: Palette | None = None
    objects: list[SceneObject] | None = Field(default=None, max_length=250)
    ground_paths: dict[PathTarget, GroundPath] | None = None
    architecture: ArchitectureRecord | None = None
    crowds: dict[Slug, CrowdRecord] | None = None
    choreography: ChoreographyRecord | None = None
    depth: "DepthSettings | None" = None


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
    library_asset: str | None = None
    rider: BodyKun | None = None
    actor: BodyKun | None = None
    vegetation: Vegetation | None = None
    articulations: list[Articulation] | None = Field(default=None, max_length=16)
    parts: list[MeshPart] | None = Field(default=None, max_length=24)
    interpolation: Interpolation | None = None
    keyframes: list[ObjectKeyframe] | None = Field(default=None, max_length=240)
