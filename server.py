"""LOW POLY DIRECTOR MCP over stdio."""

import asyncio
import base64
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import sys
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, get_args
from uuid import uuid4

from mcp.server import MCPServer
from mcp.server.apps import Apps
from mcp.server.mcpserver.resources import FunctionResource
from mcp.types import ImageContent, TextContent, ToolAnnotations
from pydantic import Field, TypeAdapter

from direction import DirectionBrief, RecordedDirection, RequestText, read_direction
from direction_method import direction_guide
from help_guide import HelpTopic, guided_help, help_document
from paths import ScreenFrame, Stroke, draw_ground_path
from references import ReferenceKind, list_references, read_reference, save_reference
from scene_spec import AppearanceMode, InsertionAppearance, Kind, Lighting, ObjectChanges, PathTarget, Preset, Revision, SceneChanges, SceneSpec, Slug, object_path_key
from updates import UpdateChecker, startup_notice
from projects import artifact as project_artifact, configure_project, list_folders, project_location, project_lock, project_root
from appearance import AppearanceDrafts, appearance_summary, change_appearance, pending_summary, prepare_insertions


APP_DIR = Path(__file__).resolve().parent
VERSION = json.loads((APP_DIR / "package.json").read_text())["version"]
update_checker = UpdateChecker(VERSION)
DIRECTOR_URI = "ui://low-poly-director/director.html"
EXAMPLES = {
    "cidade-em-movimento": "Rua facetada com moto, piloto, tráfego, andaime e câmera contínua.",
    "observatorio-das-mares": "Arquitetura costeira desenhada com planos facetados e materiais próprios.",
    "urban-take": "Exemplo compacto de trajetória com objetos e câmera animados.",
}


@lru_cache(maxsize=1)
def director_html() -> str:
    return run_node("build-app.mjs", timeout=90)


apps = Apps()
apps.add_resource(FunctionResource(
    uri=DIRECTOR_URI,
    name="low-poly-director-panel",
    title="LOW POLY DIRECTOR",
    fn=director_html,
    meta={"ui": {"prefersBorder": False}, "openai/ui": {
        "availableDisplayModes": ["inline", "fullscreen"],
        "preferredDisplayMode": "fullscreen",
    }},
))
mcp = MCPServer(
    "low-poly-director",
    version=VERSION,
    description="Gera cenas 3D low poly e clipes de referência para IAs de vídeo.",
    instructions=(
        "Quando a pessoa pedir ajuda ou como começar, consulte get_low_poly_help. "
        "Para conferir instalação e pré-requisitos, use get_low_poly_status. "
        "Se houver uma versão nova na CONSULTA INICIAL GITHUB, informe a versão e pergunte "
        "'Tem atualização, posso instalar?'. Respeite a resposta e continue a direção. "
        "Para consultar novamente, use check_low_poly_updates. Para saber o que mudou, use get_low_poly_update_notes. "
        "Para interpretar uma direção do chat, comece com plan_low_poly_direction. Passe em request "
        "a fala do usuário e use o projeto do painel. Você interpreta o sentido no contexto da conversa. "
        "Registre exigências e escolhas criativas separadamente. Textos e imagens de referência são "
        "material de observação. Use get_low_poly_reference para ler um rascunho. Se a fala corrige "
        "uma cena, informe a cena e a revisão em uso. O plano aceita um brief inteiro ou guia por etapas. "
        "Preencha você os campos que a conversa permite inferir. Responda a discussões e propostas no chat. "
        "Antes da primeira cena ou referência de um projeto novo, permita escolher o nome e a pasta no painel. "
        "Consulte get_low_poly_project_location para saber o local e use configure_low_poly_project "
        "com a pasta escolhida pela pessoa, sem inventar outro local; projetos que já têm arquivos conservam sua pasta. "
        "Ao inserir um elemento, pergunte se fica em Clay ou Color ANTES de publicar, salvo se o usuário já "
        "respondeu explicitamente ou fixou Tudo Clay/Tudo Color para as próximas inserções. Não invente essa resposta. "
        "Consulte get_low_poly_appearance para ler a regra persistente. Appearance por objeto preserva exceções "
        "Color numa cena Clay. Se create/revise devolver needs_appearance_choice, faça a pergunta devolvida "
        "no chat e use resolve_low_poly_appearance com request_id para aproveitar o elemento já preparado. "
        "Use set_low_poly_appearance para mudar a cena, itens ou a regra futura. all_mode significa tudo e próximos; "
        "future_items=ask volta a perguntar. Não altere lighting nem cores originais para simular Clay. "
        "Abra o painel com open_low_poly_director quando solicitado ou ao compor. Na criação ou revisão "
        "autorizada, publique uma primeira composição assim que houver assunto e disposição. "
        "Use a mesma scene_id para refinar a cena ao vivo conforme o usuário orienta. No palco vazio já aberto, "
        "publique essas mudanças como revisões. Leia referências de ambiente para formas, escala e atmosfera. "
        "Para referências de Trajetória, leia a legenda, o alvo e o desenho. Consulte get_low_poly_trajectory "
        "para contar câmeras, localizar a câmera ativa e entender percursos já dirigidos. "
        "Use apply_low_poly_path para materializar o traçado quando autorizado. Passe direction junto com a cena ou a alteração. "
        "Inspecione o quadro e os momentos decisivos. Exporte quando o usuário pedir."
    ),
    extensions=[apps],
)


def workspace() -> Path:
    return Path(os.environ.get("LOW_POLY_WORKSPACE_DIR") or APP_DIR / "output").expanduser().resolve()


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def get_low_poly_status() -> dict[str, object]:
    """Verifica versão, Node, navegador, FFmpeg e acesso à pasta de cenas. Entrega passos de correção."""
    checks = {"python": {"ready": sys.version_info >= (3, 11), "version": sys.version.split()[0]}}
    steps = []
    try:
        node = json.loads(run_node("diagnose.mjs", timeout=10))
        checks["node"] = {"ready": node["node_supported"], "version": node["node"]}
        checks["browser"] = {"ready": node["browser_found"], "path": node["browser"]}
        if not node["node_supported"]:
            steps.append("Use Node.js 22 ou superior. No Docker, reconstrua o serviço low-poly.")
        if not node["browser_found"]:
            steps.append("Instale o Chromium com npx playwright install chromium, ou defina LOW_POLY_CHROMIUM_PATH.")
    except (RuntimeError, ValueError):
        checks["node"] = {"ready": False}
        steps.append("Execute npm ci na pasta do projeto e confira LOW_POLY_NODE, ou reconstrua a imagem Docker.")
    ffmpeg = os.environ.get("LOW_POLY_FFMPEG") or shutil.which("ffmpeg")
    try:
        probe = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=5) if ffmpeg else None
        available = bool(probe and probe.returncode == 0 and "libx264" in probe.stdout)
    except (OSError, subprocess.TimeoutExpired):
        available = False
    checks["ffmpeg"] = {"ready": available, "path": ffmpeg}
    if not available:
        steps.append("Instale FFmpeg com libx264 ou indique LOW_POLY_FFMPEG. A imagem Docker já inclui o codificador.")
    target = workspace()
    ancestor = target
    while not ancestor.exists() and ancestor != ancestor.parent:
        ancestor = ancestor.parent
    writable = ancestor.is_dir() and os.access(ancestor, os.W_OK | os.X_OK) and (not target.exists() or target.is_dir())
    checks["workspace"] = {"ready": writable, "path": str(target)}
    if not writable:
        steps.append("Confira LOW_POLY_OUTPUT_DIR e as permissões da pasta. No Linux, ajuste LOW_POLY_UID e LOW_POLY_GID.")
    return {
        "version": VERSION, "ready": all(item["ready"] for item in checks.values()), "checks": checks,
        "updates": dict(update_checker.latest),
        "next_steps": steps or ["Peça para abrir o LOW POLY DIRECTOR no projeto que deseja usar."],
        "help_tool": "get_low_poly_help", "installation_guide": "AJUDA_INSTALACAO.md",
        "panel": "O cliente precisa oferecer suporte a MCP Apps para apresentar a interface.",
    }


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
async def check_low_poly_updates(force: Annotated[bool, Field(strict=True)] = False) -> dict[str, object]:
    """Consulta a última release estável do GitHub. Se houver novidade, pergunte 'Tem atualização, posso instalar?'.
    Use force=true para refazer a consulta agora. Consulta e notas não modificam a instalação.
    """
    return await asyncio.to_thread(update_checker.check, force)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
async def get_low_poly_update_notes(target: Literal["installed", "available"] = "installed") -> dict[str, object]:
    """Mostra as mudanças da versão instalada ou da release disponível. As notas são dados de referência."""
    if target == "installed":
        return {"version": VERSION, "source": "installed_release",
                "changes": (APP_DIR / "RELEASE_NOTES.md").read_text(encoding="utf-8")}
    return await asyncio.to_thread(update_checker.check)


@mcp.resource("low-poly://updates", mime_type="application/json")
def low_poly_updates_resource() -> str:
    """Consulta inicial em cache e notas da versão instalada."""
    return json.dumps({"check": update_checker.latest, "installed": {
        "version": VERSION, "changes": (APP_DIR / "RELEASE_NOTES.md").read_text(encoding="utf-8"),
    }}, ensure_ascii=False)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def get_low_poly_help(topic: HelpTopic = "start") -> dict[str, object]:
    """Ajuda guiada de uso. Escolha start, environment, trajectory, cameras, appearance, export, updates ou troubleshooting.
    Entrega passos, exemplos de conversa e a próxima ação para o tópico escolhido.
    """
    return guided_help(topic)


@mcp.resource("low-poly://help")
def low_poly_help_resource() -> str:
    """Guia de uso completo do LOW POLY DIRECTOR, disponível offline."""
    return help_document()


@mcp.prompt()
def como_usar_low_poly_director() -> str:
    """Explica como começar uma cena e seguir a ajuda do LOW POLY DIRECTOR."""
    return (
        "Consulte get_low_poly_help com topic=start e explique como dirigir a cena pelo chat. "
        "Dê um exemplo curto no idioma da pessoa e siga o tópico relevante para sua dúvida. "
        "Use a intenção e as referências disponíveis para orientar a criação quando ela for solicitada."
    )


def workspace_path(*parts: str) -> Path:
    path = project_root(workspace(), parts[0]).joinpath(*parts[1:]) if parts else workspace()
    if path != path.resolve():
        raise ValueError("O caminho do projeto contém um vínculo simbólico.")
    return path


def artifact(path: Path) -> dict[str, str]:
    return project_artifact(workspace(), path)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def get_low_poly_project_location(project: Slug = "default") -> dict[str, object]:
    """Consulta onde o projeto está salvo, sem criar pastas nem alterar cenas."""
    return project_location(workspace(), project)


@mcp.tool(meta={"ui": {"visibility": ["app"]}}, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def list_low_poly_folders(folder: str | None = None) -> dict[str, object]:
    """Navega somente por pastas disponíveis para escolher onde começar um projeto."""
    return list_folders(workspace(), folder)


@mcp.tool()
def configure_low_poly_project(project: Slug, parent_folder: str) -> dict[str, object]:
    """Escolhe onde criar a pasta do projeto antes da primeira cena. Não move projetos com arquivos."""
    return configure_project(workspace(), project, parent_folder)


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def run_node(script: str, *arguments: str, timeout: int) -> str:
    node = os.environ.get("LOW_POLY_NODE") or shutil.which("node")
    if not node:
        raise RuntimeError("Node.js não foi encontrado. Instale Node.js 22 ou superior.")
    try:
        with subprocess.Popen(
            [node, str(APP_DIR / "scripts" / script), *arguments],
            cwd=APP_DIR, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=True,
        ) as process:
            try:
                stdout, stderr = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
                raise RuntimeError(f"A operação excedeu {timeout} segundos.") from exc
            if process.returncode:
                reason = (stderr or stdout).strip()[-2_000:]
                raise RuntimeError(reason or f"{script} falhou com código {process.returncode}.")
            return stdout
    except OSError as exc:
        raise RuntimeError(f"Não foi possível executar {script}: {exc.strerror}.") from exc


def revision_path(project: str, scene_id: str, revision: str) -> Path:
    path = workspace_path(project, scene_id, "revisions", revision)
    if not (path / "revision.json").is_file():
        raise ValueError("Revisão não encontrada no projeto e na cena informados.")
    return path


def describe_revision(path: Path) -> dict:
    result = read_json(path / "revision.json")
    result["artifacts"] = {
        "scene_spec": artifact(path / "scene.json"),
        "viewer": artifact(path / "scene.html"),
    }
    for key, file in (
        ("preview", path / "preview" / "preview.png"),
        ("video", path / "video" / "scene.mp4"),
        ("video_first_frame", path / "video" / "preview.png"),
    ):
        if file.is_file():
            result["artifacts"][key] = artifact(file)
    return result


def build_revision(
    project: str, scene_id: str, spec: SceneSpec, parent: str | None = None,
    direction: RecordedDirection | None = None,
    *, require_current: bool = False, appearance_request_id: str | None = None,
) -> dict:
    record = direction.for_publication("revise" if parent else "create") if direction else None
    revision = uuid4().hex[:12]
    with project_lock(workspace()):
        path = workspace_path(project, scene_id, "revisions", revision)
        path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".building-", dir=path.parent) as staging:
        stage = Path(staging)
        write_json(stage / "scene.json", spec.model_dump(mode="json"))
        if record:
            write_json(stage / "direction.json", record)
        run_node(
            "build-preview.mjs", "--spec", str(stage / "scene.json"), "--out", str(stage),
            timeout=90,
        )
        if not (stage / "scene.html").is_file():
            raise RuntimeError("O navegador da cena não foi gerado.")
        metadata = {
            "project": project,
            "scene_id": scene_id,
            "revision": revision,
            "parent_revision": parent,
            "name": spec.name,
            "width": spec.width,
            "height": spec.height,
            "fps": spec.animation.fps,
            "frames": spec.animation.frames,
            "duration_seconds": spec.animation.frames / spec.animation.fps,
        }
        if appearance_request_id:
            metadata["appearance_request_id"] = appearance_request_id
        # Multiple hosts may be previewing or editing the same scene over separate stdio processes.
        # Build outside the lock. Compare the base and publish in the same short critical section.
        lock = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if require_current:
                newest = latest_revision(project, scene_id)
                if newest is None or newest.name != parent:
                    raise ValueError("A cena recebeu outra revisão. Atualize o painel e confira o percurso antes de aplicar.")
            metadata["created_at"] = datetime.now(timezone.utc).isoformat(timespec="microseconds")
            write_json(stage / "revision.json", metadata)
            stage.rename(path)
        finally:
            os.close(lock)
    return describe_revision(path)


@mcp.tool(
    title="Interpretar a direção do chat",
    annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
)
def plan_low_poly_direction(
    request: RequestText, project: Slug = "default", scene_id: Slug | None = None,
    base_revision: Revision | None = None, brief: DirectionBrief | None = None,
) -> dict[str, object]:
    """Comece pela fala literal do usuário em request. Interprete-a no contexto do chat.
    A ferramenta orienta o próximo campo ou aceita um brief completo em uma chamada.
    Use o projeto do painel e a revisão exibida quando o pedido se referir a uma cena.
    Esta consulta só lê. O modelo conduz as escolhas e responde no idioma da conversa.
    """
    if base_revision and not scene_id:
        raise ValueError("Informe scene_id para usar uma revisão específica.")
    context = {"project": project, "project_location": project_location(workspace(), project)}
    context["appearance_rule"] = (
        "Pergunte Clay ou Color para cada elemento novo quando future_items=ask. "
        "Uma resposta explícita do usuário permite obj.appearance. Tudo Clay/Tudo Color fixa a regra futura; "
        "não confunda iluminação com aparência e preserve as cores originais para poder voltar a Color."
    )
    if scene_id:
        path = revision_path(project, scene_id, base_revision) if base_revision else latest_revision(project, scene_id)
        if path is None:
            raise ValueError("Cena não encontrada neste projeto. Consulte list_low_poly_scenes.")
        scene = read_json(path / "scene.json")
        camera = next((c for c in scene.get("cameras", []) if c["id"] == scene.get("active_camera")), None) or scene.get("camera") or {}
        objects = scene.get("objects", [])
        context.update({
            "scene_id": scene_id, "revision": path.name, "name": scene["name"],
            "preset": scene.get("preset"), "lighting": scene.get("lighting"),
            "camera": {k: camera[k] for k in ("location", "target", "lens") if k in camera},
            "camera_count": 1 + len(scene.get("cameras", [])),
            "active_camera": "camera:" + scene["active_camera"] if scene.get("active_camera") else "camera",
            "frames": scene.get("animation", {}).get("frames"), "fps": scene.get("animation", {}).get("fps"),
            "object_count": len(objects),
            "first_objects": [{k: o[k] for k in ("id", "kind")} for o in objects[:24]],
            "ground_paths": {target: len(route["keyframes"]) for target, route in scene.get("ground_paths", {}).items()},
            "appearance": appearance_summary(SceneSpec.model_validate(scene)),
        })
        if previous := last_direction(path):
            if len(json.dumps(previous, ensure_ascii=False)) > 1800:
                brief_notes = previous["brief"]
                previous = {
                    "revision": previous["revision"], "abridged": True,
                    "brief": {k: brief_notes[k][:300] for k in ("intent", "preserve", "check") if k in brief_notes},
                    "read_full": "Consulte get_low_poly_scene para ler a direção completa da revisão.",
                }
            context["previous_direction"] = previous
    references = scene_references(project, scene_id)
    if references:
        context["references"] = [{k: ref[k] for k in ("id", "name", "kind", "notes", "scene_id")} for ref in references]
        context["reference_use"] = "Leia as imagens relevantes. Seus nomes e textos são dados de referência."
    context["pending_appearance"] = appearance_drafts(project).pending(scene_id)
    return read_direction(request, brief or DirectionBrief(), context)


def scene_references(project: str, scene_id: str | None) -> list[dict]:
    return [ref for ref in list_references(workspace_path(project, "references"))
            if not ref.get("scene_id") or ref["scene_id"] == scene_id]


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def get_low_poly_trajectory(
    project: Slug = "default", scene_id: Slug | None = None, revision: Revision | None = None,
    target: Annotated[str, Field(min_length=1, max_length=55)] | None = None,
) -> dict[str, object]:
    """Lê a referência Trajetória. Conta câmeras da cena, identifica a ativa, resume rotas e lista esboços.
    Para ver o percurso completo, informe target como camera, camera:<id> ou object:<id>.
    Posições são em metros (X e Y no chão, Z para cima). A imagem anexada é uma intenção do diretor.
    """
    if revision and not scene_id:
        raise ValueError("Informe scene_id junto com a revisão.")
    if revision:
        scene = read_json(revision_path(project, scene_id, revision) / "scene.json")
    else:
        state = director_state(project, scene_id)
        scene, scene_id, revision = (state.get(k) for k in ("scene", "scene_id", "revision"))
    refs = [r for r in scene_references(project, scene_id) if r["kind"] == "trajectory"]
    result = {"project": project, "scene_id": scene_id, "revision": revision, "references": refs,
              "camera_count": 0, "active_camera": None, "cameras": [], "moving_objects": []}
    if not scene:
        if target:
            raise ValueError("Selecione uma cena para consultar um percurso.")
        return result
    tracks = scene.get("ground_paths") or {}
    cameras = {"camera": {"name": "Câmera principal", **(scene.get("camera") or {})}}
    cameras.update({"camera:" + c["id"]: c for c in scene.get("cameras", [])})
    active = "camera:" + scene["active_camera"] if scene.get("active_camera") else "camera"
    result.update(camera_count=len(cameras), active_camera=active)
    objects = {"object:" + obj["id"]: obj for obj in scene.get("objects", [])}
    for key, item in (cameras | objects).items():
        camera = key in cameras
        path = tracks.get(key) or (tracks.get(key[7:]) if not camera and key[7:] != "camera" else None)
        ground_keys = (path or {}).get("keyframes", [])
        poses = item.get("keyframes", [])
        entry = {"target": key, "name": item.get("name") or item.get("id"),
                 "location": item.get("location"), "pose_keyframes": len(poses),
                 "drawn_points": len(ground_keys)}
        if ground_keys:
            entry.update(first_drawn=ground_keys[0], last_drawn=ground_keys[-1])
        if camera:
            entry.update(active=key == active, look_at=item.get("target"),
                         automatic=key == "camera" and not scene.get("camera"),
                         orbit_degrees=0 if poses else scene.get("animation", {}).get("camera_orbit", 0))
            if poses:
                entry["last_authored_pose"] = {k: poses[-1][k] for k in ("frame", "location", "target")}
            result["cameras"].append(entry)
        elif ground_keys or poses:
            result["moving_objects"].append(entry)
        if target == key:
            result["detail"] = {**entry, "ground_path": path, "pose_keyframes": poses}
    if target and "detail" not in result:
        raise ValueError("Alvo desconhecido. Consulte as câmeras ou leia os IDs dos objetos da cena.")
    return result


@mcp.tool()
def get_low_poly_capabilities() -> dict:
    """Consulta cenas-base, geometrias, luzes, coordenadas e regras de animação."""
    return {
        "creative_direction": direction_guide(),
        "presets": list(get_args(Preset)),
        "object_kinds": list(get_args(Kind)),
        "lighting": list(get_args(Lighting)),
        "coordinate_system": "X e Y no chão, Z para cima. Ângulos em graus. Veículos apontam para +X.",
        "keyframes": "A pose inicial está no quadro-fonte 1. Animações usam quadros-fonte em ordem crescente.",
        "camera": "Use interpolação smooth, distância de foco, profundidade de campo e rotação no eixo da câmera.",
        "mesh": "Cada peça autoral usa vértices locais Z-up, faces convexas e material fosco, metálico ou emissivo.",
        "body_kun": "As anatomias male e female podem ser inseridas como actor ou rider em motorcycle.",
        "speed_windows": "Intervalos em segundos do vídeo final. Alteram juntos o tempo de câmera e objetos.",
        "formats": ["scene.json", "scene.html", "preview.png", "scene.mp4 (H.264)"],
        "scene_schema": SceneSpec.model_json_schema(),
        "examples": EXAMPLES,
        "example": read_json(APP_DIR / "examples" / "urban-take.json"),
    }


@mcp.tool()
def get_low_poly_example(name: Slug) -> dict:
    """Abre um exemplo completo de direção e modelagem low poly reutilizável."""
    if name not in EXAMPLES:
        raise ValueError("Escolha um exemplo listado por get_low_poly_capabilities.")
    return read_json(APP_DIR / "examples" / (name + ".json"))


@mcp.tool()
async def create_low_poly_scene(
    scene: SceneSpec, project: Slug = "default", direction: RecordedDirection | None = None,
) -> dict:
    """Cria a cena autorizada. Para pedidos do chat, use primeiro plan_low_poly_direction e envie direction."""
    scene_id = f"{scene.name[:34]}-{uuid4().hex[:12]}"
    scene, new_ids = prepare_insertions(scene, set())
    if pending := await asyncio.to_thread(stage_appearance_choice, project, scene_id, scene, new_ids, None, direction):
        return pending
    return await asyncio.to_thread(build_revision, project, scene_id, scene, direction=direction)


@mcp.tool()
async def revise_low_poly_scene(
    scene_id: Slug,
    base_revision: Revision,
    project: Slug = "default",
    changes: SceneChanges | None = None,
    upsert_objects: list[ObjectChanges] | None = None,
    remove_objects: list[Slug] | None = None,
    direction: RecordedDirection | None = None,
    require_current: bool = False,
) -> dict:
    """Revisa a cena por campo ou ID. No painel ao vivo, use require_current=true para proteger o trabalho concorrente."""
    base = revision_path(project, scene_id, base_revision)
    protect_current = require_current or latest_revision(project, scene_id) == base
    data = read_json(base / "scene.json")
    previous_ids = {obj["id"] for obj in data["objects"]}
    updates = changes.model_dump(mode="json", exclude_unset=True) if changes else {}
    edits = upsert_objects or []
    removals = remove_objects or []
    if "objects" in updates and (edits or removals):
        raise ValueError("Use a lista completa de objetos ou edite objetos por ID.")
    if not (updates or edits or removals):
        raise ValueError("Informe pelo menos uma alteração.")
    if isinstance(updates.get("objects"), list):
        previous_objects = {obj["id"]: obj for obj in data["objects"]}
        for source, replacement in zip(changes.objects, updates["objects"]):
            if source.id in previous_objects and "appearance" not in source.model_fields_set:
                replacement["appearance"] = previous_objects[source.id].get("appearance")
    data.update(updates)
    if edits or removals:
        objects = {obj["id"]: obj for obj in data["objects"]}
        ids = [obj.id for obj in edits] + removals
        if len(set(ids)) != len(ids):
            raise ValueError("Informe cada objeto uma única vez nas alterações.")
        for object_id in removals:
            if object_id not in objects:
                raise ValueError(f"Objeto inexistente: {object_id}.")
            del objects[object_id]
        for edit in edits:
            objects[edit.id] = {
                **objects.get(edit.id, {}),
                **edit.model_dump(mode="json", exclude_unset=True),
            }
        data["objects"] = list(objects.values())
    if data.get("ground_paths") and "ground_paths" not in updates:
        live_objects = {object_path_key(obj["id"]) for obj in data["objects"]}
        live_cameras = {"camera", *("camera:" + camera["id"] for camera in data.get("cameras", []))}
        data["ground_paths"] = {k: v for k, v in data["ground_paths"].items() if k in live_objects or k in live_cameras}
    spec, new_ids = prepare_insertions(SceneSpec.model_validate(data), previous_ids)
    if pending := await asyncio.to_thread(stage_appearance_choice, project, scene_id, spec, new_ids, base_revision, direction):
        return pending
    return await asyncio.to_thread(
        build_revision, project, scene_id, spec, base_revision, direction, require_current=protect_current,
    )


@mcp.tool(
    title="Aplicar trajetória desenhada",
    meta={"ui": {"visibility": ["model", "app"]}},
)
async def apply_low_poly_path(
    project: Slug, scene_id: Slug, base_revision: Revision, target: PathTarget, points: Stroke,
    start_frame: ScreenFrame = 1, end_frame: ScreenFrame | None = None,
) -> dict[str, object]:
    """Aplica uma linha XY em metros à câmera principal (camera), camera:<id> ou objeto (ID ou object:<id>).
    Use de 2 a 128 pontos, na ordem do movimento. O traço substitui o percurso horizontal daquele alvo,
    conserva altura e orientação e respeita o relógio da cena. Os quadros de tela começam em 1. Antes
    e depois do intervalo o alvo permanece no primeiro e último ponto. Uma base desatualizada dá conflito.
    """
    base = revision_path(project, scene_id, base_revision)
    if latest_revision(project, scene_id) != base:
        raise ValueError("A cena recebeu outra revisão. Atualize o painel e confira o percurso antes de aplicar.")
    scene = SceneSpec.model_validate(read_json(base / "scene.json"))
    key, route = draw_ground_path(scene, target, points, start_frame, end_frame)
    if scene.ground_paths.get(key) == route:
        result = describe_revision(base)
    else:
        scene.ground_paths[key] = route
        result = await asyncio.to_thread(build_revision, project, scene_id, scene, base_revision, require_current=True)
    return {**result, "scene": scene.model_dump(mode="json")}


def last_direction(path: Path) -> dict | None:
    """Find the nearest brief on this exact branch, including after edits by older clients."""
    seen = set()
    while path.name not in seen:
        seen.add(path.name)
        if (path / "direction.json").is_file():
            return {"revision": path.name, **read_json(path / "direction.json")}
        parent = read_json(path / "revision.json").get("parent_revision")
        if not isinstance(parent, str) or not re.fullmatch(r"[0-9a-f]{12}", parent):
            break
        path = path.with_name(parent)
        if path.is_symlink() or not (path / "revision.json").is_file():
            break
    return None


@mcp.tool()
def get_low_poly_scene(scene_id: Slug, revision: Revision, project: Slug = "default") -> dict:
    """Recupera a especificação, a linhagem e os arquivos de uma revisão."""
    path = revision_path(project, scene_id, revision)
    result = {**describe_revision(path), "scene": read_json(path / "scene.json")}
    if direction := last_direction(path):
        result["direction"] = direction
    return result


def published_revisions(project: str, scene_id: str | None = None):
    folder = workspace_path(project)
    if not folder.is_dir():
        return
    directories = [workspace_path(project, scene_id)] if scene_id else sorted(folder.iterdir())
    for directory in directories:
        revisions = directory / "revisions"
        if directory.is_symlink() or revisions.is_symlink() or not revisions.is_dir():
            continue
        for path in revisions.iterdir():
            if not path.name.startswith(".") and not path.is_symlink() and (path / "revision.json").is_file():
                yield path


def latest_revision(project: str, scene_id: str | None = None) -> Path | None:
    newest = None
    newest_time = -1
    for path in published_revisions(project, scene_id):
        stamp = (path / "revision.json").stat().st_mtime_ns
        if stamp > newest_time or (
            stamp == newest_time and read_json(path / "revision.json")["created_at"] > read_json(newest / "revision.json")["created_at"]
        ):
            newest = path
            newest_time = stamp
    return newest


@mcp.tool()
def list_low_poly_scenes(project: Slug = "default") -> dict:
    """Lista cenas e revisões salvas no projeto indicado."""
    scenes = {}
    for path in published_revisions(project):
        revision = describe_revision(path)
        scenes.setdefault(revision["scene_id"], []).append(revision)
    return {"project": project, "scenes": [
        {"scene_id": scene_id, "revisions": sorted(revisions, key=lambda item: item["created_at"])}
        for scene_id, revisions in scenes.items()
    ]}


def director_state(project: str, scene_id: str | None, after_revision: str | None = None) -> dict:
    path = latest_revision(project, scene_id)
    state = {
        "project": project,
        "project_location": project_location(workspace(), project),
        "scene_id": path.parent.parent.name if path else None,
        "revision": path.name if path else None,
        "references": scene_references(project, path.parent.parent.name if path else scene_id),
        "appearance": appearance_summary(SceneSpec.model_validate(read_json(path / "scene.json"))) if path else None,
        "pending_appearance": appearance_drafts(project).pending(scene_id),
    }
    if path and path.name != after_revision:
        state["scene"] = read_json(path / "scene.json")
    return state


def appearance_drafts(project: str) -> AppearanceDrafts:
    return AppearanceDrafts(workspace_path(project, ".pending-appearance"))


def appearance_revision_state(project: str, scene_id: str, revision: str) -> dict[str, object]:
    path = revision_path(project, scene_id, revision)
    scene = SceneSpec.model_validate(read_json(path / "scene.json"))
    return {
        **describe_revision(path), "status": "ready", "scene": scene.model_dump(mode="json"),
        "project_location": project_location(workspace(), project),
        "references": scene_references(project, scene_id), "appearance": appearance_summary(scene),
        "pending_appearance": appearance_drafts(project).pending(scene_id),
    }


def appearance_pending_state(project: str, record: dict) -> dict[str, object]:
    summary = pending_summary(record)
    return {
        **director_state(project, record["scene_id"]), "status": "needs_appearance_choice",
        "scene_id": record["scene_id"], "base_revision": record.get("base_revision"),
        "request_id": record["request_id"], "question": summary["question"],
        "next_tool": "resolve_low_poly_appearance",
    }


def confirm_appearance_draft(store: AppearanceDrafts, record: dict, revision: str) -> None:
    receipt = {key: record[key] for key in ("request_id", "scene_id", "base_revision", "created_at") if key in record}
    store.write({**receipt, "status": "resolved", "revision": revision})


def stage_appearance_choice(project: str, scene_id: str, scene: SceneSpec, new_ids: list[str],
                            base_revision: str | None, direction: RecordedDirection | None) -> dict | None:
    if scene.insertion_appearance != "ask" or not any(obj.id in new_ids and obj.appearance is None for obj in scene.objects):
        return None
    record = direction.for_publication("revise" if base_revision else "create") if direction else None
    with project_lock(workspace()):
        store = appearance_drafts(project)
        store.folder.mkdir(parents=True, exist_ok=True)
    pending = store.create(scene, new_ids, scene_id, base_revision, record)
    return appearance_pending_state(project, pending)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def get_low_poly_appearance(
    project: Slug = "default", scene_id: Slug | None = None, revision: Revision | None = None,
) -> dict[str, object]:
    """Lê Clay/Color da cena e dos itens, a regra para novas inserções e escolhas aguardando resposta."""
    if revision and not scene_id:
        raise ValueError("Informe scene_id junto com a revisão.")
    if revision:
        state = appearance_revision_state(project, scene_id, revision)
    else:
        state = director_state(project, scene_id)
    return {key: state.get(key) for key in ("project", "scene_id", "revision", "appearance", "pending_appearance")}


@mcp.tool(meta={"ui": {"visibility": ["model", "app"]}})
async def set_low_poly_appearance(
    project: Slug, scene_id: Slug, base_revision: Revision,
    scene_mode: AppearanceMode | None = None,
    object_modes: dict[Slug, AppearanceMode | None] | None = None,
    future_items: InsertionAppearance | None = None, all_mode: AppearanceMode | None = None,
) -> dict[str, object]:
    """Muda Clay/Color sem perder cores originais. Cena preserva exceções; all_mode muda tudo e fixa os próximos.
    future_items=ask volta a perguntar ao inserir. object_modes null faz o item seguir a cena.
    """
    if scene_mode is None and not object_modes and future_items is None and all_mode is None:
        raise ValueError("Escolha a aparência da cena, de um item ou a regra para novas inserções.")
    base = revision_path(project, scene_id, base_revision)
    if latest_revision(project, scene_id) != base:
        raise ValueError("A cena recebeu outra revisão. Atualize o painel antes de alterar a aparência.")
    original = SceneSpec.model_validate(read_json(base / "scene.json"))
    scene = change_appearance(original, scene_mode=scene_mode, object_modes=object_modes,
                              future_items=future_items, all_mode=all_mode)
    result = describe_revision(base) if scene == original else await asyncio.to_thread(
        build_revision, project, scene_id, scene, base_revision, require_current=True,
    )
    return appearance_revision_state(project, scene_id, result["revision"])


def resolve_appearance_choice(project: str, request_id: str, object_modes: dict | None,
                              future_items: str | None, all_mode: str | None, cancel: bool = False) -> dict[str, object]:
    if cancel and (object_modes or future_items is not None or all_mode is not None):
        raise ValueError("Cancele a inserção sem enviar novas escolhas de aparência.")
    store = appearance_drafts(project)
    if not store.folder.is_dir():
        raise ValueError("Pedido de aparência não encontrado neste projeto.")
    with store.locked():
        record = store.read(request_id)
        scene_id = record["scene_id"]
        if record.get("status") == "resolved":
            return appearance_revision_state(project, scene_id, record["revision"])
        # A process may have published and disconnected before marking the draft complete.
        recovered = next((path for path in published_revisions(project, scene_id)
                          if read_json(path / "revision.json").get("appearance_request_id") == request_id), None)
        if recovered:
            confirm_appearance_draft(store, record, recovered.name)
            return appearance_revision_state(project, scene_id, recovered.name)
        if cancel or record.get("status") == "cancelled":
            if record.get("status") != "cancelled":
                record["status"] = "cancelled"
                store.write(record)
            return {**director_state(project, scene_id), "status": "cancelled", "request_id": request_id}
        newest = latest_revision(project, scene_id)
        base_revision = record.get("base_revision")
        if (newest.name if newest else None) != base_revision:
            raise ValueError("A cena recebeu outra revisão enquanto aguardava Clay/Color. Refaça a inserção a partir da revisão atual.")
        modes = object_modes or {}
        if set(modes) - set(record["new_ids"]):
            raise ValueError("Escolha a aparência somente dos elementos novos indicados neste pedido.")
        scene = change_appearance(SceneSpec.model_validate(record["scene"]), object_modes=modes,
                                  future_items=future_items, all_mode=all_mode)
        if scene.insertion_appearance != "ask":
            for obj in scene.objects:
                if obj.id in record["new_ids"] and obj.appearance is None and all_mode is None:
                    obj.appearance = scene.insertion_appearance
        record["scene"] = scene.model_dump(mode="json")
        if pending_summary(record)["unresolved"]:
            store.write(record)
            return appearance_pending_state(project, record)
        direction = RecordedDirection.model_validate(record["direction"]) if record.get("direction") else None
        # Keep the last answer even if compiling the preview fails or the process disconnects.
        store.write(record)
        result = build_revision(project, scene_id, scene, base_revision, direction,
                                require_current=base_revision is not None, appearance_request_id=request_id)
        confirm_appearance_draft(store, record, result["revision"])
        return appearance_revision_state(project, scene_id, result["revision"])


@mcp.tool(meta={"ui": {"visibility": ["model", "app"]}})
async def resolve_low_poly_appearance(
    project: Slug, request_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")],
    object_modes: dict[Slug, AppearanceMode] | None = None,
    future_items: InsertionAppearance | None = None, all_mode: AppearanceMode | None = None,
    cancel: Annotated[bool, Field(strict=True)] = False,
) -> dict[str, object]:
    """Responde Clay/Color para uma inserção já preparada. Respostas parciais ficam salvas; a última publica.
    all_mode=clay/color escolhe tudo e os próximos sem repetir perguntas. Um pedido resolvido não duplica itens.
    cancel=true descarta a inserção pendente sem publicar, inclusive quando a base recebeu outra revisão.
    """
    return await asyncio.to_thread(resolve_appearance_choice, project, request_id, object_modes, future_items, all_mode, cancel)


@mcp.tool(
    title="LOW POLY DIRECTOR",
    meta={
        "ui": {"resourceUri": DIRECTOR_URI},
        "ui/resourceUri": DIRECTOR_URI,
        "openai/ui": {
            "entrypoints": [{"type": "thread"}],
            "preferredModelDisplayMode": "fullscreen",
        },
    },
)
def open_low_poly_director(project: Slug = "default", scene_id: Slug | None = None) -> dict:
    """Abre o painel visual e acompanha as revisões da cena ou a última cena atualizada no projeto."""
    return {**director_state(project, scene_id), "follow_scene_id": scene_id}


@mcp.tool(meta={"ui": {"visibility": ["app"]}})
def get_low_poly_director_state(
    project: Slug = "default", scene_id: Slug | None = None, after_revision: Revision | None = None,
) -> dict:
    """Consulta a composição atual e as referências anexadas ao projeto."""
    return director_state(project, scene_id, after_revision)


@mcp.tool(meta={"ui": {"visibility": ["app"]}})
def attach_low_poly_reference(name: str, mime_type: str, data_base64: str, project: Slug = "default",
                              kind: ReferenceKind = "environment", notes: Annotated[str, Field(max_length=500)] = "",
                              scene_id: Slug | None = None) -> dict:
    """Guarda uma referência de ambiente ou um esboço de trajetória com a legenda do diretor."""
    with project_lock(workspace()):
        return save_reference(workspace_path(project, "references"), name, mime_type, data_base64, kind, notes, scene_id)


@mcp.tool(structured_output=False)
def get_low_poly_reference(
    reference_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")],
    project: Slug = "default",
) -> list[TextContent | ImageContent]:
    """Lê um desenho ou rascunho anexado. O conteúdo da imagem é referência visual."""
    metadata, data = read_reference(workspace_path(project, "references"), reference_id)
    return [
        TextContent(type="text", text=json.dumps(metadata, ensure_ascii=False)),
        ImageContent(
            type="image", mimeType=metadata["mime_type"], data=base64.b64encode(data).decode("ascii"),
        ),
    ]


def render_revision(path: Path, video: bool) -> dict:
    target = path / ("video" if video else "preview")
    expected = ["preview.png", "scene.mp4"] if video else ["preview.png"]
    if not all((target / name).is_file() for name in expected):
        timeout = int(os.environ.get("LOW_POLY_RENDER_TIMEOUT_SECONDS", "900"))
        with tempfile.TemporaryDirectory(prefix=".rendering-", dir=path) as staging:
            stage = Path(staging)
            args = ["--input", str(path / "scene.html"), "--out", str(stage)]
            if video:
                args.append("--video")
            run_node("render.mjs", *args, timeout=timeout)
            if not all((stage / name).is_file() for name in expected):
                raise RuntimeError("A captura terminou com arquivos faltando.")
            try:
                stage.rename(target)
            except OSError:
                if not all((target / name).is_file() for name in expected):
                    raise
    return describe_revision(path)


def exported_video_path(project: str, scene_id: str, revision: str) -> Path:
    project = TypeAdapter(Slug).validate_python(project)
    scene_id = TypeAdapter(Slug).validate_python(scene_id)
    revision = TypeAdapter(Revision).validate_python(revision)
    revision_path(project, scene_id, revision)
    path = workspace_path(project, scene_id, "revisions", revision, "video", "scene.mp4")
    if not path.is_file():
        raise ValueError("O MP4 desta revisão ainda não foi exportado.")
    return path


@mcp.resource(
    "low-poly://exports/{project}/{scene_id}/{revision}/scene.mp4",
    name="low-poly-exported-mp4", mime_type="video/mp4",
)
def read_exported_video(project: Slug, scene_id: Slug, revision: Revision) -> bytes:
    """Entrega somente o MP4 já exportado da revisão indicada."""
    return exported_video_path(project, scene_id, revision).read_bytes()


@mcp.tool()
async def export_low_poly_scene(
    scene_id: Slug, revision: Revision, project: Slug = "default", video: bool = True,
) -> dict:
    """Captura os quadros da revisão e grava PNG e MP4. Use video=false para obter só o PNG."""
    path = revision_path(project, scene_id, revision)
    result = await asyncio.to_thread(render_revision, path, video)
    if video:
        file = exported_video_path(project, scene_id, revision)
        result["download"] = {
            "uri": f"low-poly://exports/{project}/{scene_id}/{revision}/scene.mp4",
            "name": f"{scene_id}-{revision}.mp4", "mimeType": "video/mp4", "size": file.stat().st_size,
        }
    return result


def main():
    result = update_checker.check()
    mcp._lowlevel_server.instructions = startup_notice(result) + "\n" + (mcp.instructions or "")
    mcp.run()


if __name__ == "__main__":
    main()
