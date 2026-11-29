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
from paths import Handles, Looks, ScreenFrame, Stroke, draw_ground_path, segment_lengths, source_frame
from trajectories import LIMIT as TRAJECTORY_LIMIT, EntryId, EntryName, TrajectoryStore
from references import ReferenceKind, list_references, read_reference, save_reference
from scene_spec import GroundPath, AppearanceMode, InsertionAppearance, Kind, Lighting, ObjectChanges, PathAim, PathInterpolation, PathTarget, Preset, Revision, SceneChanges, SceneSpec, Slug, object_path_key
from updates import UpdateChecker, startup_notice
from projects import artifact as project_artifact, configure_project, list_folders, project_location, project_lock, project_root
from appearance import AppearanceDrafts, appearance_summary, change_appearance, pending_summary, prepare_insertions
from camera_moves import (CardId, CardStore, CardText, Language, Library, Move, MoveId, Seconds, compile_prompt,
                          deck_state, suggest, write_prompt)
from composition import SceneSubject, Setting, compose, recorded_request, visual_review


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
        "Para criar uma cena a partir de uma descrição, use compose_low_poly_scene: o motor escolhe o ambiente, "
        "gera detalhes recorrentes, câmera e prévia, e devolve uma revisão visual. Para um assunto fora dos "
        "modelos internos, envie subjects com o mínimo de identidade e posição; use create_low_poly_scene "
        "quando for necessária geometria autoral. Corrija avisos da revisão visual antes de declarar a cena pronta. "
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
        "Inspecione o quadro e os momentos decisivos. Exporte quando o usuário pedir. "
        "Quando o diretor descrever um movimento de câmera para o prompt da IA de vídeo, use suggest_camera_movement "
        "com a descrição dele, o sujeito e o intervalo. Mostre a sugestão no chat como citação recuada (> “texto”) "
        "com o intervalo de tempo, e adicione o card com add_camera_card para ele aparecer no painel no tempo exato. "
        "O diretor pode retirar, editar ou desligar cards pelo chat ou pelo painel; use update_camera_card e remove_camera_card. "
        "Cards só entram no prompt.txt quando enabled=true. Para guardar um movimento novo do diretor, use save_camera_movement. "
        "A exportação entrega o MP4 e o prompt.txt com os cards e seus tempos. "
        "Trajetos salvos (até 10 por cena) guardam a rota exata de um alvo, ou a ausência de rota quando o movimento é "
        "autoral; use list/save/get/restore/remove_low_poly_trajectory. Salvar ou carregar não publica a cena; "
        "restore_low_poly_trajectory publica somente quando o diretor pedir para voltar a um trajeto e deve receber "
        "expected_library_version devolvida por get_low_poly_saved_trajectory, para não trocar a prévia por outra versão. "
        "Toda cena guarda, no próprio histórico, a trajetória inicial de cada alvo: a primeira rota desenhada para ele. "
        "Quando o diretor pedir para voltar ao início, mostre-a com get_low_poly_initial_trajectory e publique com "
        "reset_low_poly_trajectory (to=initial, ou to=authored para tirar o traço e voltar ao movimento original), "
        "passando expected_initial_revision. "
        "O motor não tem física: objetos seguem keyframes e trajetórias e podem se atravessar. Depois de mudar movimentos "
        "e antes de exportar, use check_low_poly_contacts. Ela usa caixas aproximadas: trate cada item como possível contato, "
        "confira o quadro indicado antes de afirmar que um objeto atravessa outro e, se o contato não foi pedido, proponha o ajuste."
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
    """Builds and renders: the panel, previews and video capture."""
    return node_script(script, *arguments, timeout=timeout)


def node_script(script: str, *arguments: str, timeout: int) -> str:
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
    if (path / "visual-review.json").is_file():
        result["visual_review"] = read_json(path / "visual-review.json")
    result["artifacts"] = {
        "scene_spec": artifact(path / "scene.json"),
        "viewer": artifact(path / "scene.html"),
    }
    for key, file in (
        ("preview", path / "preview" / "preview.png"),
        ("inspection", path / "preview" / "inspection.json"),
        ("video", path / "video" / "scene.mp4"),
        ("video_first_frame", path / "video" / "preview.png"),
        ("prompt", path / "video" / "prompt.txt" if (path / "video" / "prompt.txt").is_file() else path / "prompt.txt"),
    ):
        if file.is_file():
            result["artifacts"][key] = artifact(file)
    return result


def build_revision(
    project: str, scene_id: str, spec: SceneSpec, parent: str | None = None,
    direction: RecordedDirection | None = None,
    *, require_current: bool = False, appearance_request_id: str | None = None,
    capture_preview: bool = False,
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
        preview_error = None
        if capture_preview:
            try:
                run_node("render.mjs", "--input", str(stage / "scene.html"), "--out", str(stage / "preview"), timeout=120)
            except RuntimeError as exc:
                preview_error = str(exc).splitlines()[0][:240]
        inspection_file = stage / "preview" / "inspection.json"
        inspection = read_json(inspection_file) if inspection_file.is_file() else None
        review = visual_review(spec, direction.request if direction else None,
                               stage / "preview" / "preview.png", inspection)
        if preview_error:
            review["status"] = "review"
            review["warnings"].append("A captura da prévia falhou; confira o navegador de renderização: " + preview_error)
        write_json(stage / "visual-review.json", review)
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
            entry.update(first_drawn=ground_keys[0], last_drawn=ground_keys[-1],
                         interpolation=path.get("interpolation", "linear"), aim=path.get("aim", "keep"),
                         drawn_length_m=round(sum(segment_lengths(GroundPath.model_validate(path))), 3))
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
        "composition": "compose_low_poly_scene monta rua urbana, Manhattanhenge, vila costeira e terreiro da caatinga a partir do pedido literal; assuntos fora desses ambientes exigem subjects ou malha autoral.",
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
async def compose_low_poly_scene(
    request: RequestText, project: Slug = "default", name: Slug | None = None,
    setting: Setting = "auto", subjects: list[SceneSubject] | None = None,
    width: Annotated[int, Field(ge=160, le=3840, multiple_of=2)] = 1280,
    height: Annotated[int, Field(ge=90, le=2160, multiple_of=2)] = 720,
    direction: RecordedDirection | None = None,
) -> dict[str, object]:
    """Cria uma cena pelo pedido literal. O motor monta cenário, detalhe e câmera e confere a prévia.
    Para um assunto não reconhecido, informe subjects (ID, tipo e, se necessário, posição) ou use
    create_low_poly_scene para geometria autoral. Não acrescente pessoas ou carros sem pedido atual.
    """
    if direction and direction.request != request:
        raise ValueError("O pedido literal deve ser o mesmo da direção registrada.")
    spec = compose(request, name, setting, subjects, width, height, direction.brief if direction else None)
    if spec is None:
        return {"status": "needs_subjects", "message": (
            "O motor não identificou um ambiente ou assunto seguro para compor. "
            "Informe setting e subjects com os elementos centrais, ou use create_low_poly_scene para malha autoral. "
            "Nenhuma cena foi publicada."),
            "supported_settings": ["urban_street", "coastal_village", "homestead", "studio"]}
    direction = direction or recorded_request(request, spec)
    direction.for_publication("create")
    scene_id = f"{spec.name[:34]}-{uuid4().hex[:12]}"
    spec, new_ids = prepare_insertions(spec, set())
    if pending := await asyncio.to_thread(stage_appearance_choice, project, scene_id, spec, new_ids, None, direction, True):
        return pending
    result = await asyncio.to_thread(build_revision, project, scene_id, spec, direction=direction, capture_preview=True)
    review = result["visual_review"]
    capture_failed = any(warning.startswith("A captura da prévia falhou") for warning in review["warnings"])
    return {**result, "status": "ready" if review["status"] == "ready" else "needs_refinement",
            "next_tool": None if review["status"] == "ready" else (
                "get_low_poly_status" if capture_failed else "revise_low_poly_scene")}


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
    interpolation: PathInterpolation = "linear", handles: Handles | None = None,
    aim: PathAim = "keep", aim_yaw: Annotated[float, Field(ge=-180, le=180)] = 0,
    aim_pitch: Annotated[float, Field(ge=-80, le=80)] = 0, looks: Looks | None = None,
) -> dict[str, object]:
    """Aplica uma linha XY em metros à câmera principal (camera), camera:<id> ou objeto (ID ou object:<id>).
    Use de 2 a 128 pontos, na ordem do movimento. O traço substitui o percurso horizontal daquele alvo,
    conserva altura e orientação e respeita o relógio da cena. Os quadros de tela começam em 1. Antes
    e depois do intervalo o alvo permanece no primeiro e último ponto. Uma base desatualizada dá conflito.
    interpolation=bezier faz uma curva que passa pelos pontos: handles traz, para cada ponto e na mesma ordem,
    handle_in/handle_out (XY absolutos em metros) e node_mode (smooth alinha as alças; corner permite quina).
    Sem handles, a curva recebe alças suaves automáticas. A velocidade segue o comprimento real da curva.
    Câmeras: aim=keep mantém a direção dirigida; aim=path gira a câmera para olhar ao longo do trajeto, com
    aim_yaw (giro, graus) e aim_pitch (inclinação, graus) como ajuste geral. looks traz um marcador por ponto, na
    mesma ordem: look_yaw e look_pitch (graus, só com aim=path) e height_offset (Y em metros, positivo sobe; vale
    também com aim=keep, porque é posição). Os valores são interpolados no tempo de cada trecho e somados à direção e
    à altura autorais; a mira é calculada depois da altura. Assim a câmera pode olhar para baixo, descer sob um batente
    e voltar ao nível dentro da casa. Ponto repetido é descartado junto com seu marcador. Lente e roll ficam iguais.
    """
    base = revision_path(project, scene_id, base_revision)
    if latest_revision(project, scene_id) != base:
        raise ValueError("A cena recebeu outra revisão. Atualize o painel e confira o percurso antes de aplicar.")
    scene = SceneSpec.model_validate(read_json(base / "scene.json"))
    key, route = draw_ground_path(scene, target, points, start_frame, end_frame, interpolation, handles,
                                  aim, aim_yaw, aim_pitch, looks)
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
    if path:
        review_path = path / "visual-review.json"
        state["visual_review"] = read_json(review_path) if review_path.is_file() else None
        state["camera_cards"] = deck_state(CardStore(path.parent.parent).read(), revision_timing(path)["duration"])
        library = TrajectoryStore(path.parent.parent).read()
        state["saved_trajectories"] = {"version": library.version, "count": len(library.entries), "limit": TRAJECTORY_LIMIT}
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
                            base_revision: str | None, direction: RecordedDirection | None,
                            capture_preview: bool = False) -> dict | None:
    if scene.insertion_appearance != "ask" or not any(obj.id in new_ids and obj.appearance is None for obj in scene.objects):
        return None
    record = direction.for_publication("revise" if base_revision else "create") if direction else None
    with project_lock(workspace()):
        store = appearance_drafts(project)
        store.folder.mkdir(parents=True, exist_ok=True)
    pending = store.create(scene, new_ids, scene_id, base_revision, record, capture_preview)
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
                                require_current=base_revision is not None, appearance_request_id=request_id,
                                capture_preview=record.get("capture_preview", False))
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


# ------------------------------------------------------------ camera movement cards

def camera_library() -> Library:
    return Library(workspace())


def revision_timing(path: Path) -> dict:
    """Name, size and clock of a revision; older or minimal revision.json files fall back to scene.json."""
    info = read_json(path / "revision.json")
    try:
        scene = read_json(path / "scene.json")
    except (OSError, ValueError):
        scene = {}
    animation = scene.get("animation") or {}
    fps = info.get("fps") or animation.get("fps") or 24
    frames = info.get("frames") or animation.get("frames") or 120
    return {"name": info.get("name") or scene.get("name") or path.parent.parent.name,
            "width": info.get("width") or scene.get("width") or 960, "height": info.get("height") or scene.get("height") or 540,
            "fps": fps, "frames": frames, "duration": frames / fps}


def scene_timing(project: str, scene_id: str) -> tuple[Path, dict]:
    path = latest_revision(project, scene_id)
    if path is None:
        raise ValueError("Cena não encontrada neste projeto. Consulte list_low_poly_scenes.")
    return path, revision_timing(path)


def cards_result(project: str, scene_id: str, **extra) -> dict[str, object]:
    path, info = scene_timing(project, scene_id)
    deck = CardStore(path.parent.parent).read()
    return {"project": project, "scene_id": scene_id, "revision": path.name,
            "duration_seconds": info["duration"], "camera_cards": deck_state(deck, info["duration"]), **extra}


@mcp.tool(title="Sugerir movimento de câmera", meta={"ui": {"visibility": ["model", "app"]}},
          annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def suggest_camera_movement(
    description: Annotated[str, Field(min_length=2, max_length=600)],
    subject: Annotated[str, Field(min_length=1, max_length=80)] | None = None,
    subject_en: Annotated[str, Field(min_length=1, max_length=80)] | None = None,
    language: Language = "pt",
    start: Seconds | None = None, end: Seconds | None = None,
    with_secondary: bool | None = None,
    limit: Annotated[int, Field(ge=1, le=6, strict=True)] = 3,
) -> dict[str, object]:
    """Procura na biblioteca o movimento que traduz a descrição do diretor e escreve a linha do prompt.
    Passe o sujeito com artigo (“o motoqueiro”) para concordar o texto. Em language=en, informe subject_en.
    with_secondary=false impede a segunda câmera sugerida; true ou omitido a aceita quando a biblioteca combina.
    Só consulta: para pôr no prompt, adicione o card escolhido com add_camera_card.
    """
    seconds = end - start if start is not None and end is not None and end > start else None
    result = suggest(camera_library(), description, subject=subject, subject_en=subject_en, language=language,
                     seconds=seconds, limit=limit, with_secondary=with_secondary)
    if start is not None and end is not None:
        result["interval"] = {"start": start, "end": end}
    return result


@mcp.tool(title="Biblioteca de movimentos de câmera", annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def list_camera_movements(category: Annotated[str, Field(max_length=40)] | None = None) -> dict[str, object]:
    """Lista os movimentos da biblioteca (guia inicial e entradas do diretor) e as regras de movimento."""
    library = camera_library()
    moves, rules, usage = library.load()
    entries = [{"id": m.id, "name": m.name, "category": m.category, "what": m.what, "use_when": m.use_when,
                "start_frame": m.start_frame, "lenses": m.lenses, "source": m.source.get("kind"), "uses": usage.get(m.id, 0)}
               for m in moves.values() if not category or m.category == category]
    result = {"moves": entries, "categories": sorted({m.category for m in moves.values()}), "rules": rules}
    if library.skipped:
        result["ignored_moves"] = library.skipped
        result["note"] = "Entradas salvas com template inválido foram ignoradas; salve-as de novo com save_camera_movement."
    return result


@mcp.tool(title="Salvar movimento na biblioteca")
def save_camera_movement(move: Move) -> dict[str, object]:
    """Guarda um movimento do diretor na biblioteca, que cresce com o uso. Um id existente é substituído pela
    versão do diretor. Use prompt_pt com {subject}, {de_subject} ou {a_subject} e {lens}; liste palavras-chave
    em keywords (sufixo * aceita variações, como persegu*). Salve só com a autorização do diretor."""
    return {"saved": camera_library().save(move)}


@mcp.tool(title="Ler cards de câmera", meta={"ui": {"visibility": ["model", "app"]}},
          annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def get_camera_cards(scene_id: Slug, project: Slug = "default") -> dict[str, object]:
    """Lista os cards de movimento da cena, com intervalo, texto e se estão incluídos no prompt."""
    return cards_result(project, scene_id)


@mcp.tool(title="Adicionar card de câmera", meta={"ui": {"visibility": ["model", "app"]}})
def add_camera_card(
    scene_id: Slug, text: CardText, start: Seconds, end: Seconds, project: Slug = "default",
    enabled: bool = True, move_id: MoveId | None = None, secondary_move_id: MoveId | None = None,
    base_version: Annotated[int, Field(ge=0)] | None = None,
) -> dict[str, object]:
    """Adiciona ao prompt um card de movimento no intervalo em segundos do vídeo final.
    Informe move_id e secondary_move_id quando o texto veio de suggest_camera_movement."""
    path, info = scene_timing(project, scene_id)
    deck, card = CardStore(path.parent.parent).add(
        text=text, start=start, end=end, duration=info["duration"], enabled=enabled,
        move_id=move_id, secondary_move_id=secondary_move_id, base_version=base_version)
    camera_library().record_use(move_id, secondary_move_id)
    return cards_result(project, scene_id, card=card.model_dump(mode="json"))


@mcp.tool(title="Editar card de câmera", meta={"ui": {"visibility": ["model", "app"]}})
def update_camera_card(
    scene_id: Slug, card_id: CardId, project: Slug = "default",
    text: CardText | None = None, start: Seconds | None = None, end: Seconds | None = None,
    enabled: bool | None = None, base_version: Annotated[int, Field(ge=0)] | None = None,
) -> dict[str, object]:
    """Altera texto, intervalo ou inclusão no prompt (enabled) de um card. Campos omitidos continuam iguais."""
    path, info = scene_timing(project, scene_id)
    deck, card = CardStore(path.parent.parent).update(
        card_id, duration=info["duration"], base_version=base_version,
        text=text, start=start, end=end, enabled=enabled)
    return cards_result(project, scene_id, card=card.model_dump(mode="json"))


@mcp.tool(title="Retirar card de câmera", meta={"ui": {"visibility": ["model", "app"]}})
def remove_camera_card(
    scene_id: Slug, card_id: CardId, project: Slug = "default",
    base_version: Annotated[int, Field(ge=0)] | None = None,
) -> dict[str, object]:
    """Retira um card da cena. Para só tirá-lo do prompt e mantê-lo à mão, use update_camera_card com enabled=false."""
    path, _ = scene_timing(project, scene_id)
    CardStore(path.parent.parent).remove(card_id, base_version=base_version)
    return cards_result(project, scene_id, removed=card_id)


def prompt_for_revision(project: str, scene_id: str, revision: str) -> tuple[Path, str]:
    path = revision_path(project, scene_id, revision)
    info = revision_timing(path)
    text = compile_prompt(scene_name=info["name"], revision=revision, width=info["width"], height=info["height"],
                          fps=info["fps"], frames=info["frames"], deck=CardStore(path.parent.parent).read(),
                          video_name=f"{scene_id}-{revision}.mp4")
    return path, text


def prompt_download(project: str, scene_id: str, revision: str, file: Path) -> dict[str, object]:
    return {"uri": f"low-poly://exports/{project}/{scene_id}/{revision}/prompt.txt",
            "name": f"{scene_id}-{revision}-prompt.txt", "mimeType": "text/plain", "size": file.stat().st_size}


@mcp.tool(title="Gerar prompt.txt", meta={"ui": {"visibility": ["model", "app"]}})
def export_camera_prompt(scene_id: Slug, revision: Revision, project: Slug = "default") -> dict[str, object]:
    """Grava o prompt.txt da revisão com os cards incluídos e seus tempos, sem renderizar o vídeo."""
    path, text = prompt_for_revision(project, scene_id, revision)
    folder = path / "video" if (path / "video" / "scene.mp4").is_file() else path
    file = write_prompt(folder, text)
    return {**describe_revision(path), "prompt_text": text, "prompt_download": prompt_download(project, scene_id, revision, file)}


@mcp.resource(
    "low-poly://exports/{project}/{scene_id}/{revision}/prompt.txt",
    name="low-poly-camera-prompt", mime_type="text/plain",
)
def read_camera_prompt(project: Slug, scene_id: Slug, revision: Revision) -> str:
    """Entrega o prompt.txt já gerado da revisão indicada."""
    project = TypeAdapter(Slug).validate_python(project)
    scene_id = TypeAdapter(Slug).validate_python(scene_id)
    revision = TypeAdapter(Revision).validate_python(revision)
    path = revision_path(project, scene_id, revision)
    for file in (path / "video" / "prompt.txt", path / "prompt.txt"):
        if file.is_file():
            return file.read_text(encoding="utf-8")
    raise ValueError("O prompt.txt desta revisão ainda não foi gerado.")


# ------------------------------------------------------------ contact check

ContactClearance = Annotated[float, Field(ge=0, le=5)]


def contact_report(path: Path, clearance: float) -> dict[str, object]:
    # Read-only analysis; it calls Node directly so it never counts as a render.
    report = json.loads(node_script("check-contacts.mjs", "--spec", str(path / "scene.json"),
                                 "--clearance", str(clearance), timeout=180))
    def sec(value: float) -> str:
        return f"{value:.2f}".replace(".", ",") + " s"

    lines = []
    for contact in report["contacts"]:
        worst = f"; pior em {sec(contact['worst_seconds'])}" if "worst_seconds" in contact else ""
        lines.append(f"Possível contato entre {contact['a']} e {contact['b']} de {sec(contact['start_seconds'])} a "
                     f"{sec(contact['end_seconds'])} (quadros {contact['start_frame']}–{contact['end_frame']}{worst}).")
    for near in report["near_misses"]:
        lines.append(f"{near['a']} passa a menos de {str(clearance).replace('.', ',')} m de {near['b']} de "
                     f"{sec(near['start_seconds'])} a {sec(near['end_seconds'])}.")
    report["summary"] = lines or ["Nenhum possível contato entre objetos nesta revisão."]
    report["ok"] = not report["contacts"]
    report["method"] = ("Caixas aproximadas: a caixa orientada de cada objeto e a caixa alinhada aos eixos precisam se "
                        "sobrepor no mesmo quadro. Formas côncavas, terreno em malha e peças articuladas podem acusar "
                        "contato sem toque real; confira o quadro indicado antes de afirmar.")
    return report


@mcp.tool(title="Conferir contatos entre objetos", meta={"ui": {"visibility": ["model", "app"]}},
          annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
async def check_low_poly_contacts(
    scene_id: Slug, project: Slug = "default", revision: Revision | None = None, clearance: ContactClearance = 0.3,
) -> dict[str, object]:
    """Aponta, quadro a quadro, possíveis contatos entre objetos. O motor não tem física: keyframes e trajetórias
    podem fazer uma moto passar por dentro de um carro sem aviso. contacts lista sobreposições das caixas aproximadas
    (confirme olhando o quadro); near_misses lista passagens a menos de clearance metros (0 desliga).
    Sem revision, usa a mais recente da cena."""
    path = revision_path(project, scene_id, revision) if revision else latest_revision(project, scene_id)
    if path is None:
        raise ValueError("Cena não encontrada neste projeto. Consulte list_low_poly_scenes.")
    report = await asyncio.to_thread(contact_report, path, clearance)
    return {"project": project, "scene_id": scene_id, "revision": path.name, **report}


# ------------------------------------------------------------ saved trajectories (up to 10 per scene)

def route_key(target: str) -> str:
    """Editor target (camera, camera:<id>, object:<id>) → key in scene.ground_paths."""
    return object_path_key(target.removeprefix("object:")) if target.startswith("object:") else target


def editor_target(target: str) -> str:
    """Canonical target used by the panel; legacy bare object IDs remain readable."""
    if target == "camera" or target.startswith(("camera:", "object:")):
        return target
    return "object:" + target


def entry_data(entry) -> dict[str, object]:
    data = entry.model_dump(mode="json")
    data["target"] = editor_target(data["target"])
    return data


def entry_check(scene: dict, target: str, path: dict | None, clock: dict | None = None) -> dict[str, object]:
    """Whether a saved route still fits the scene: the target exists and its times lie inside the current clock."""
    problems = []
    key = route_key(target)
    cameras = {"camera", *("camera:" + c["id"] for c in scene.get("cameras", []))}
    objects = {object_path_key(o["id"]) for o in scene.get("objects", [])}
    if key not in cameras and key not in objects:
        problems.append("O alvo deste trajeto não existe mais na cena.")
    animation = SceneSpec.model_validate(scene).animation
    last = source_frame(animation.frames, animation)
    if path is not None:
        keys = path["keyframes"]
        if keys[0]["frame"] < 1 - 1e-9 or keys[-1]["frame"] > last + 1e-9:
            problems.append(f"Os tempos do trajeto vão até o quadro-fonte {keys[-1]['frame']:.2f}, "
                            f"mas a cena agora termina no {last:.2f}. Nada foi cortado: ajuste o trajeto ou a duração.")
        if not problems:
            try:
                SceneSpec.model_validate({**scene, "ground_paths": {**scene.get("ground_paths", {}), key: path}})
            except ValueError as error:
                problems.append(str(error).splitlines()[-1])
    current = {"frames": animation.frames, "fps": animation.fps,
               "speed_windows": [w.model_dump(mode="json") for w in animation.speed_windows]}
    published = scene.get("ground_paths", {}).get(key)
    return {"ok": not problems, "problems": problems, "key": key,
            "clock_changed": clock is not None and clock != current, "current_clock": current,
            "applied": (published == path) if path is not None else (published is None)}


def saved_list(project: str, scene_id: str) -> dict[str, object]:
    latest = latest_revision(project, scene_id)
    if latest is None:
        raise ValueError("Cena não encontrada neste projeto. Consulte list_low_poly_scenes.")
    scene = read_json(latest / "scene.json")
    library = TrajectoryStore(latest.parent.parent).read()
    entries = []
    for entry in library.entries:
        data = entry_data(entry)
        check = entry_check(scene, entry.target, data["path"], data["clock"])
        entries.append({**data, "kind": "autoral" if entry.path is None else entry.path.interpolation,
                        "status": "aplicado" if check["applied"] else "salvo", "check": check})
    return {"project": project, "scene_id": scene_id, "revision": latest.name, "version": library.version,
            "limit": TRAJECTORY_LIMIT, "entries": entries}


@mcp.tool(title="Listar trajetos salvos", meta={"ui": {"visibility": ["model", "app"]}},
          annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def list_low_poly_trajectories(scene_id: Slug, project: Slug = "default") -> dict[str, object]:
    """Lista os até 10 trajetos salvos da cena, com alvo, forma, mira e se cada um é o aplicado agora."""
    return saved_list(project, scene_id)


@mcp.tool(title="Salvar trajeto", meta={"ui": {"visibility": ["model", "app"]}})
def save_low_poly_trajectory(
    scene_id: Slug, name: EntryName, target: PathTarget, project: Slug = "default",
    path: GroundPath | None = None, from_scene: bool = False,
    base_version: Annotated[int, Field(ge=0)] | None = None, replace_id: EntryId | None = None,
) -> dict[str, object]:
    """Guarda uma cópia nomeada da rota de um alvo, sem publicar a cena. from_scene=true copia a rota aplicada na
    revisão mais recente, ou a ausência de rota quando o alvo se move só pelos keyframes autorais. Senão, envie path
    (formato de ground_paths). No limite de 10, informe replace_id para substituir um trajeto escolhido pelo diretor."""
    latest = latest_revision(project, scene_id)
    if latest is None:
        raise ValueError("Cena não encontrada neste projeto. Consulte list_low_poly_scenes.")
    scene = read_json(latest / "scene.json")
    key = route_key(target)
    target = editor_target(target)
    if from_scene:
        if path is not None:
            raise ValueError("Use from_scene=true ou envie path, não os dois.")
        stored = scene.get("ground_paths", {}).get(key)
        path = GroundPath.model_validate(stored) if stored is not None else None
    data = path.model_dump(mode="json") if path is not None else None
    check = entry_check(scene, target, data)
    if not check["ok"]:
        raise ValueError(" ".join(check["problems"]))
    animation = SceneSpec.model_validate(scene).animation
    clock = {"frames": animation.frames, "fps": animation.fps,
             "speed_windows": [w.model_dump(mode="json") for w in animation.speed_windows]}
    _, entry = TrajectoryStore(latest.parent.parent).save(
        name=name, target=target, path=path, clock=clock, base_version=base_version, replace_id=replace_id)
    return {**saved_list(project, scene_id), "saved": entry_data(entry)}


@mcp.tool(title="Ler trajeto salvo", meta={"ui": {"visibility": ["model", "app"]}},
          annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def get_low_poly_saved_trajectory(scene_id: Slug, entry_id: EntryId, project: Slug = "default") -> dict[str, object]:
    """Devolve um trajeto salvo e se ele ainda cabe na cena atual (alvo e tempos), sem publicar nada."""
    latest = latest_revision(project, scene_id)
    if latest is None:
        raise ValueError("Cena não encontrada neste projeto. Consulte list_low_poly_scenes.")
    version, stored = TrajectoryStore(latest.parent.parent).get_with_version(entry_id)
    entry = entry_data(stored)
    entry["library_version"] = version
    return {"project": project, "scene_id": scene_id, "revision": latest.name, "entry": entry,
            "check": entry_check(read_json(latest / "scene.json"), entry["target"], entry["path"], entry["clock"])}


@mcp.tool(title="Voltar a um trajeto salvo", meta={"ui": {"visibility": ["model", "app"]}})
async def restore_low_poly_trajectory(
    scene_id: Slug, entry_id: EntryId, base_revision: Revision,
    expected_library_version: Annotated[int, Field(ge=0)], project: Slug = "default",
) -> dict[str, object]:
    """Publica de novo, exatamente, a rota guardada no trajeto (ou remove a rota, se ele era autoral), protegido
    pela revisão de origem. Passe expected_library_version devolvida por get_low_poly_saved_trajectory; se a entrada
    mudou depois da prévia, a publicação é recusada. Só use quando o diretor pedir para voltar a esse trajeto."""
    base = revision_path(project, scene_id, base_revision)
    if latest_revision(project, scene_id) != base:
        raise ValueError("A cena recebeu outra revisão. Atualize o painel e confira o percurso antes de aplicar.")
    library_version, entry = TrajectoryStore(base.parent.parent).get_with_version(entry_id)
    if expected_library_version != library_version:
        raise ValueError("Este trajeto salvo mudou desde a prévia. Carregue-o novamente antes de aplicar.")
    data = read_json(base / "scene.json")
    path = entry.path.model_dump(mode="json") if entry.path is not None else None
    check = entry_check(data, entry.target, path)
    if not check["ok"]:
        raise ValueError(" ".join(check["problems"]))
    routes = dict(data.get("ground_paths") or {})
    if path is None:
        routes.pop(check["key"], None)
    else:
        routes[check["key"]] = path
    if routes == (data.get("ground_paths") or {}):
        result = describe_revision(base)
    else:
        spec = SceneSpec.model_validate({**data, "ground_paths": routes})
        result = await asyncio.to_thread(build_revision, project, scene_id, spec, base_revision, require_current=True)
    published = revision_path(project, scene_id, result["revision"])
    return {**result, "scene": read_json(published / "scene.json"), "restored": entry_data(entry)}


def first_drawn_route(path: Path, key: str) -> tuple[Path, dict] | None:
    """The first route ever drawn for this target on the current lineage: the oldest revision that has it.

    It is read from the revision history, so every project and scene has it, including ones made before this
    existed, and nothing is stored or rewritten to keep it."""
    first, seen = None, set()
    while path.name not in seen:
        seen.add(path.name)
        route = (read_json(path / "scene.json").get("ground_paths") or {}).get(key)
        if route is not None:
            first = (path, route)
        parent = read_json(path / "revision.json").get("parent_revision")
        if not isinstance(parent, str) or not re.fullmatch(r"[0-9a-f]{12}", parent):
            break
        path = path.with_name(parent)
        if path.is_symlink() or not (path / "revision.json").is_file():
            break
    return first


def revision_clock(path: Path) -> dict[str, object]:
    animation = SceneSpec.model_validate(read_json(path / "scene.json")).animation
    return {"frames": animation.frames, "fps": animation.fps,
            "speed_windows": [w.model_dump(mode="json") for w in animation.speed_windows]}


@mcp.tool(title="Ler trajetória inicial", meta={"ui": {"visibility": ["model", "app"]}},
          annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def get_low_poly_initial_trajectory(scene_id: Slug, target: str, project: Slug = "default") -> dict[str, object]:
    """Mostra a trajetória inicial de um alvo: a primeira rota desenhada para ele nesta cena, tirada do histórico
    de revisões, e se ela ainda cabe na cena atual. Mostra também o movimento original, sem traço. Não publica."""
    latest = latest_revision(project, scene_id)
    if latest is None:
        raise ValueError("Cena não encontrada neste projeto. Consulte list_low_poly_scenes.")
    data = read_json(latest / "scene.json")
    key = route_key(editor_target(target))
    found = first_drawn_route(latest, key)
    current = (data.get("ground_paths") or {}).get(key)
    initial = None
    if found:
        origin, route = found
        clock = revision_clock(origin)
        initial = {
            "id": origin.name, "name": "Trajetória inicial", "target": editor_target(target), "reset": "initial",
            "revision": origin.name, "created_at": read_json(origin / "revision.json").get("created_at"),
            "path": route, "clock": clock, "check": entry_check(data, key, route, clock), "is_current": current == route,
        }
    return {
        "project": project, "scene_id": scene_id, "revision": latest.name, "target": editor_target(target), "key": key,
        "initial": initial,
        "authored": {"id": "000000000000", "name": "Movimento original, sem traço", "target": editor_target(target),
                     "reset": "authored", "path": None, "check": entry_check(data, key, None), "is_current": current is None},
    }


@mcp.tool(title="Voltar à trajetória inicial", meta={"ui": {"visibility": ["model", "app"]}})
async def reset_low_poly_trajectory(
    scene_id: Slug, target: str, base_revision: Revision,
    to: Literal["initial", "authored"] = "initial",
    expected_initial_revision: Revision | None = None, project: Slug = "default",
) -> dict[str, object]:
    """Volta a trajetória de um alvo ao início, protegido pela revisão de origem. to="initial" republica exatamente
    a primeira rota desenhada para o alvo (veja get_low_poly_initial_trajectory); to="authored" remove o traço e
    devolve o movimento original da cena. Passe expected_initial_revision da prévia: se o histórico mudou, a
    publicação é recusada. Só use quando o diretor pedir para voltar ao início."""
    base = revision_path(project, scene_id, base_revision)
    if latest_revision(project, scene_id) != base:
        raise ValueError("A cena recebeu outra revisão. Atualize o painel e confira o percurso antes de aplicar.")
    data = read_json(base / "scene.json")
    key = route_key(editor_target(target))
    path = None
    origin = None
    if to == "initial":
        found = first_drawn_route(base, key)
        if found is None:
            raise ValueError("Este alvo ainda não teve trajetória desenhada: o movimento atual já é o inicial.")
        origin, path = found
        if expected_initial_revision is not None and expected_initial_revision != origin.name:
            raise ValueError("A trajetória inicial deste alvo mudou desde a prévia. Carregue-a novamente.")
    check = entry_check(data, editor_target(target), path)
    if not check["ok"]:
        raise ValueError(" ".join(check["problems"]))
    routes = dict(data.get("ground_paths") or {})
    if path is None:
        routes.pop(key, None)
    else:
        routes[key] = path
    if routes == (data.get("ground_paths") or {}):
        result = describe_revision(base)
    else:
        spec = SceneSpec.model_validate({**data, "ground_paths": routes})
        result = await asyncio.to_thread(build_revision, project, scene_id, spec, base_revision, require_current=True)
    published = revision_path(project, scene_id, result["revision"])
    return {**result, "scene": read_json(published / "scene.json"),
            "reset": {"to": to, "target": editor_target(target), "initial_revision": origin.name if origin else None}}


@mcp.tool(title="Remover trajeto salvo", meta={"ui": {"visibility": ["model", "app"]}})
def remove_low_poly_trajectory(
    scene_id: Slug, entry_id: EntryId, project: Slug = "default", base_version: Annotated[int, Field(ge=0)] | None = None,
) -> dict[str, object]:
    """Remove um trajeto salvo da biblioteca da cena. A cena publicada não muda."""
    latest = latest_revision(project, scene_id)
    if latest is None:
        raise ValueError("Cena não encontrada neste projeto. Consulte list_low_poly_scenes.")
    TrajectoryStore(latest.parent.parent).remove(entry_id, base_version)
    return saved_list(project, scene_id)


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
    """Captura os quadros da revisão e grava PNG e MP4. Com vídeo, grava junto o prompt.txt dos cards de câmera.
    Use video=false para obter só o PNG."""
    path = revision_path(project, scene_id, revision)
    result = await asyncio.to_thread(render_revision, path, video)
    if video:
        file = exported_video_path(project, scene_id, revision)
        result["download"] = {
            "uri": f"low-poly://exports/{project}/{scene_id}/{revision}/scene.mp4",
            "name": f"{scene_id}-{revision}.mp4", "mimeType": "video/mp4", "size": file.stat().st_size,
        }
        # Cards can change after a cached render, so the prompt is rewritten on every export.
        _, text = prompt_for_revision(project, scene_id, revision)
        prompt = write_prompt(path / "video", text)
        result = {**result, **{"artifacts": describe_revision(path)["artifacts"]}}
        result["prompt_text"] = text
        result["prompt_download"] = prompt_download(project, scene_id, revision, prompt)
        # Exporting never fails because of the check, but the director hears about possible contacts.
        try:
            contacts = await asyncio.to_thread(contact_report, path, 0)
            result["contacts"] = {"ok": contacts["ok"], "summary": contacts["summary"], "items": contacts["contacts"]}
        except (RuntimeError, ValueError) as error:
            result["contacts"] = {"ok": None, "summary": [f"Conferência de contatos indisponível: {error}"], "items": []}
    return result


def main():
    result = update_checker.check()
    mcp._lowlevel_server.instructions = startup_notice(result) + "\n" + (mcp.instructions or "")
    mcp.run()


if __name__ == "__main__":
    main()
