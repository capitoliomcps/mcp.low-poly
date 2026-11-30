"""LOW POLY DIRECTOR MCP over stdio."""

import asyncio
import base64
import fcntl
import gzip
import hashlib
import io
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
from PIL import Image

from mcp.server import MCPServer
from mcp.server.apps import Apps
from mcp.server.mcpserver.resources import FunctionResource
from mcp.types import CallToolResult, ImageContent, ResourceLink, TextContent, ToolAnnotations
from pydantic import Field, TypeAdapter

from direction import DirectionBrief, RecordedDirection, RequestText, read_direction
from direction_method import direction_guide
from help_guide import HelpTopic, guided_help, help_document
from paths import Handles, Looks, ScreenFrame, Stroke, draw_ground_path, segment_lengths, source_frame
from trajectories import LIMIT as TRAJECTORY_LIMIT, EntryId, EntryName, TrajectoryStore
from references import ReferenceKind, list_references, read_reference, save_reference
from scene_spec import Camera, DepthSettings, GroundPath, AppearanceMode, InsertionAppearance, Kind, Lighting, ObjectChanges, PathAim, PathInterpolation, PathTarget, Position, Preset, Revision, SceneChanges, SceneSpec, Slug, object_path_key
from updates import UpdateChecker, startup_notice
from projects import artifact as project_artifact, configure_project, list_folders, project_location, project_lock, project_root
from appearance import AppearanceDrafts, appearance_summary, change_appearance, pending_summary, prepare_insertions
from camera_moves import (CardId, CardStore, CardText, Language, Library, Move, MoveId, Seconds, compile_prompt,
                          deck_state, suggest, write_prompt)
from composition import SceneSubject, Setting, compose, recorded_request, visual_review
from cinematic_director import CameraMove, plan_camera_move
from architecture_spec import ArchitectureParameters
from architecture import architecture_method, plan_architecture, architecture_scene, architecture_objects, architecture_review
from crowd_spec import CrowdParameters
from crowds import generate_crowd
from asset_rules import asset_method
from library_assets import catalog as library_catalog, nature_parts, pro_motions, vehicle_path
from choreography_spec import ChoreographyPlan, ChoreographyRecord
from choreography import (choreography_method, compile_choreography, prepare_choreography, structural_review,
                          event_timeline, scene_story_prompt)
from functional_spaces import OpeningParameters, opening_objects
from chat_media import collect_artifacts, get_artifact, archive_revision, read_artifact
from render_jobs import JobStore
from download_links import sign_download


APP_DIR = Path(__file__).resolve().parent
VERSION = json.loads((APP_DIR / "package.json").read_text())["version"]
update_checker = UpdateChecker(VERSION)
DIRECTOR_URI = "ui://low-poly-director/director.html"
EXAMPLES = {
    "cidade-em-movimento": "Rua facetada com moto, piloto, tráfego, andaime e câmera contínua.",
    "observatorio-das-mares": "Arquitetura costeira desenhada com planos facetados e materiais próprios.",
    "urban-take": "Exemplo compacto de trajetória com objetos e câmera animados.",
    "coreografia-porta": "Plano contínuo com porta de vão real, folha articulada, entrada de câmera e folgas declaradas.",
    "coreografia-produto": "Ensaio de produto com evento causal, identidade protegida, velocidade e leitura no quadro.",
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
def modeling_scope():
    if os.environ.get("LOW_POLY_MODELING_CLIENT") == "openai":
        return ("No Codex e ChatGPT, as regras de modelagem são o mínimo obrigatório. "
                "Amplie a geometria com malhas autorais, volumes e detalhes da referência quando melhorar a cena. "
                "Preserve escala, vãos, profundidade, topologia, continuidade, aparência e validação visual.")
    return "Siga os métodos e limites de modelagem do MCP para cada família de elementos e valide a cena."



mcp = MCPServer(
    "low-poly-director",
    version=VERSION,
    description="Gera cenas 3D low poly e clipes de referência para IAs de vídeo.",
    instructions=(modeling_scope() + "\n" +
        "No modo Chat, conduza a cena por ferramentas e mensagens, sem exigir Work ou abrir o painel. "
        "Mostre imagens com preview_low_poly_scene; exportações longas usam start_low_poly_render e "
        "get_low_poly_render_job. Entregue downloads com get_low_poly_downloads. Só afirme que está pronto "
        "quando o job terminar com sucesso; retome por scene_id/revision/job_id, sem iniciar outro igual. "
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
        "Para arquitetura reproduzível a partir de referência, use get_low_poly_architecture_method e "
        "plan_low_poly_architecture; separe observed_features de medidas assumidas. Não invente uma leitura de imagem. "
        "Use generate_low_poly_architecture para executar os parâmetros resolvidos. Mesma receita, versão e semente "
        "geram os mesmos volumes e fachadas. Consulte get_low_poly_architecture antes de refinar uma receita existente. "
        "Implantação, recuos, alturas, ritmo de fachada e cobertura vêm antes de pessoas e veículos. "
        "Novas receitas architecture/2 usam paredes espessas, interiores vazios, vãos recortados, vidro recuado e relevos sólidos. "
        "Não simule profundidade por cor, sombra pintada ou planos coplanares. Declare medidas e suposições; "
        "confira frente, lateral e oblíqua em Color, Clay e profundidade antes de aprovar a arquitetura. "
        "Use export_low_poly_depth para guardar evidência geométrica com faixa métrica fixa na animação e PNG de 16 bits. "
        "Profundidade não certifica fidelidade à referência; preserve as proporções observadas. Receitas architecture/1 "
        "permanecem legacy até uma migração explícita. Inspeção Clay/Profundidade não muda a aparência autoral. "
        "A revisão estrutural não certifica fidelidade à foto: inspecione a prévia e corrija as proporções relevantes. "
        "Depois da arquitetura, para multidões use plan_low_poly_crowd e generate_low_poly_crowd. Informe quantidade "
        "ou densidade, corredores, sentidos, velocidades, afastamentos, obstáculos e semente. Sem corredores "
        "declarados, leia a receita arquitetônica ou descreva areas explicitamente; não adivinhe pela caixa de uma malha. "
        "Se a quantidade não couber, ajuste os parâmetros; não publique uma multidão parcial como se estivesse completa. "
        "Para vegetação e veículos consulte get_low_poly_asset_rules. Escolha uma família reconhecível, preserve "
        "proporções e sustentação e só varie parâmetros permitidos. Vegetação usa kind=tree com vegetation e "
        "escala uniforme; veículos reutilizam variantes nativas com rodas/eixos montados e escala uniforme. "
        "Não substitua árvores urbanas por cones ou veículos por caixas genéricas. Fora do catálogo, modele "
        "a silhueta autoral e inspecione perfil, frente, suporte no piso e integração com o cenário. "
        "Para ações sincronizadas use get_low_poly_choreography_method e plan_low_poly_choreography. "
        "Para uma órbita, aproximação, subida, descida ou acompanhamento simples da câmera, use "
        "plan_low_poly_camera_move e direct_low_poly_camera_move. O motor preserva objetos e lente e pede "
        "edição autoral quando a câmera já tem trajetória ou cues protegidos. Confira o movimento em vários quadros. "
        "Body-kuns usam o rig original; actor.gait=run anima a corrida pela distância percorrida, "
        "sem reconstruir anatomia ou alterar personagens sentados. "
        "Declare preparação, instante decisivo e consequência, participantes, cues em segundos do vídeo final, "
        "identidades e quantidades protegidas. configure_low_poly_choreography publica o contrato sem reescrever "
        "as animações autorais. Trechos de um plano contínuo pertencem à mesma câmera; não crie várias câmeras "
        "só porque a descrição enumera ângulos sucessivos. Plano contínuo, lente fixa e números são escolhas do projeto. "
        "Use juntas locais de malhas e poses de piloto para ações articuladas, sem alegar física automática. "
        "Portas/janelas atravessadas precisam de vãos reais: plan_low_poly_opening gera a parede recortada e "
        "folha opcional articulada; insira seu objeto via revise_low_poly_scene, com a escolha de aparência. "
        "Antes de concluir/exportar, confira check_low_poly_choreography: momentos, oclusão, tamanho na imagem, "
        "folgas aproximadas, lente e velocidade. Uma caixa não comprova passagem de centímetros. Não alegue "
        "animação apenas por ter escrito o evento. Preserve o contrato em todas as revisões; redefina identidades "
        "somente quando o usuário tiver pedido alterar a referência aprovada. A exportação inclui o roteiro completo. "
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
        "Abra o painel com open_low_poly_director quando solicitado. Na criação ou revisão "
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
        "A exportação entrega MP4 e prompt.txt com roteiro, identidades, ações, referências e os cards habilitados com seus tempos. "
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
    """Ajuda guiada de uso. Escolha start, environment, architecture, crowds, assets, choreography, trajectory, cameras, appearance, export, updates ou troubleshooting.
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


@mcp.tool(meta={"ui": {"visibility": ["model", "app"]}}, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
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
    if (path / "choreography-check" / "choreography-review.json").is_file():
        result["choreography_review"] = read_json(path / "choreography-check" / "choreography-review.json")
    result["artifacts"] = {
        "scene_spec": artifact(path / "scene.json"),
        "viewer": artifact(path / "scene.html"),
    }
    if any(obj.get("kind") == "library_vehicle" for obj in read_json(path / "scene.json").get("objects", [])):
        result["viewer_local_only"] = True
    for key, file in (
        ("preview", path / "preview" / "preview.png"),
        ("inspection", path / "preview" / "inspection.json"),
        ("video", path / "video" / "scene.mp4"),
        ("video_first_frame", path / "video" / "preview.png"),
        ("prompt", path / "video" / "prompt.txt" if (path / "video" / "prompt.txt").is_file() else path / "prompt.txt"),
        ("choreography_review", path / "choreography-check" / "choreography-review.json"),
    ):
        if file.is_file():
            result["artifacts"][key] = artifact(file)
    index = path / "depth" / "latest.json"
    if index.is_file():
        if index != index.resolve():
            raise ValueError("O caminho de profundidade contém um vínculo simbólico.")
        try:
            variant = read_json(index)["variant"]
            if not isinstance(variant, str) or not re.fullmatch(r"[0-9a-f]{24}", variant):
                raise KeyError("variant")
        except (json.JSONDecodeError, KeyError, TypeError):
            result["depth_warning"] = "Índice de profundidade incompleto. Exporte novamente para reconstruí-lo."
        else:
            files = depth_files(path, variant)
            try:
                depth_metadata = read_json(files["depth_metadata"])
                valid = depth_cache_valid(path, variant, depth_metadata["source"])
            except (KeyError, json.JSONDecodeError, TypeError, FileNotFoundError):
                valid = False
            if valid:
                result["artifacts"].update({key: artifact(file) for key, file in files.items()})
                result["depth_metadata"] = depth_metadata
            else:
                result["depth_warning"] = "Exportação de profundidade incompleta. Exporte novamente para reconstruí-la."
    return result


def build_revision(
    project: str, scene_id: str, spec: SceneSpec, parent: str | None = None,
    direction: RecordedDirection | None = None,
    *, require_current: bool = False, appearance_request_id: str | None = None,
    capture_preview: bool = False, allow_choreography_change: bool = False, rebaseline_choreography: bool = False,
) -> dict:
    for item in spec.objects:
        if item.kind == "library_vehicle":
            vehicle_path(item.library_asset)
    previous_spec = None
    if parent:
        previous_data = read_json(revision_path(project, scene_id, parent) / "scene.json")
        if previous_data.get("choreography"):
            previous_spec = SceneSpec.model_validate(previous_data)
    if parent and (spec.choreography or previous_spec):
        require_current = True
    spec = prepare_choreography(spec, previous_spec, allow_change=allow_choreography_change, rebaseline=rebaseline_choreography)
    record = direction.for_publication("revise" if parent else "create") if direction else None
    revision = uuid4().hex[:12]
    with project_lock(workspace()):
        current_head = latest_revision(project, scene_id)
        if current_head and read_json(current_head / "scene.json").get("choreography"):
            require_current = True
            if parent != current_head.name:
                raise ValueError("A cena atual tem um contrato protegido. Use a revisão atual; uma base antiga não pode retirar a continuidade.")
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
        depth_error = None
        if capture_preview and spec.architecture and spec.architecture.parameters.facade_mode == "volumetric":
            try:
                render_depth_revision(stage, spec, spec.depth or DepthSettings(), False, 1)
            except (RuntimeError, ValueError) as exc:
                depth_error = "Prévia de profundidade indisponível: " + str(exc).splitlines()[0][:240]
        inspection_file = stage / "preview" / "inspection.json"
        inspection = read_json(inspection_file) if inspection_file.is_file() else None
        review = visual_review(spec, direction.request if direction else None,
                               stage / "preview" / "preview.png", inspection)
        if preview_error:
            review["status"] = "review"
            review["warnings"].append("A captura da prévia falhou; confira o navegador de renderização: " + preview_error)
        if depth_error:
            review["status"] = "review"
            review["warnings"].append(depth_error)
        if spec.choreography:
            choreography_report = audit_choreography_revision(stage, spec, capture=capture_preview)
            review["choreography"] = choreography_report
            if choreography_report["status"] != "ready":
                review["status"] = "review"
                review["warnings"].extend(choreography_report["warnings"])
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
            newest = latest_revision(project, scene_id)
            protected_head = newest and read_json(newest / "scene.json").get("choreography")
            if require_current or protected_head:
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
        "modeling_scope": modeling_scope(),
        "architecture_method": architecture_method(),
        "depth": {"settings": DepthSettings.model_json_schema(), "tool": "export_low_poly_depth",
                  "encoding": "linear-view-z-uint16", "near_is_white": True,
                  "note": "Faixa fixa por animação; PNG 16 bits para dados, PNG/MP4 8 bits para prévia. Não é distância radial nem Clay."},
        "asset_rules": asset_method(),
        "crowd_parameters": CrowdParameters.model_json_schema(),
        "choreography_method": choreography_method(),
        "presets": list(get_args(Preset)),
        "object_kinds": list(get_args(Kind)),
        "lighting": list(get_args(Lighting)),
        "coordinate_system": "X e Y no chão, Z para cima. Ângulos em graus. Veículos apontam para +X.",
        "keyframes": "A pose inicial está no quadro-fonte 1. Animações usam quadros-fonte em ordem crescente.",
        "camera": "Use interpolação smooth, distância de foco, profundidade de campo e rotação no eixo da câmera.",
        "mesh": "Cada peça autoral usa vértices locais Z-up, faces convexas e material fosco, metálico ou emissivo.",
        "characters": "A malha visível é sempre o Body-kun original male/female. actor.motion transfere um dos 24 clipes Pro da Universal Animation Library; universal_male/female usam o mesmo Body-kun com movimentos Pro padrão. Consulte list_low_poly_character_motions.",
        "body_kun": "As anatomias originais male e female continuam disponíveis como actor ou rider em motorcycle.",
        "local_asset_library": "list_low_poly_library_assets inventaria natureza CC0 e veículos locais; add_low_poly_nature_asset e add_low_poly_vehicle_asset inserem modelos na cena sem Blender. Veículos licenciados só têm visualizador local e exportações PNG/MP4.",
        "composition": "compose_low_poly_scene monta rua urbana, Manhattanhenge, vila costeira e terreiro da caatinga a partir do pedido literal; assuntos fora desses ambientes exigem subjects ou malha autoral.",
        "cinematic_direction": "plan_low_poly_camera_move propõe e direct_low_poly_camera_move publica órbita, aproximação, subida, descida ou acompanhamento preservando a identidade espacial; actor.gait aceita walk ou run sobre Body-kun.",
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


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def get_low_poly_architecture_method() -> dict[str, object]:
    """Método arquitetônico independente do agente: observar, separar evidências/suposições, parametrizar,
    modelar, conferir a prévia e guardar a receita. Não cria nem altera cenas."""
    return {**architecture_method(), "parameter_schema": ArchitectureParameters.model_json_schema()}


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def get_low_poly_asset_rules(category: Literal["all", "vegetation", "vehicles", "characters"] = "all") -> dict[str, object]:
    """Regras de qualidade por família: silhueta, construção, proporções, variação e implantação. Use antes de
    inserir vegetação ou veículos. A biblioteca não certifica beleza automaticamente; confira o resultado visual."""
    return asset_method(category)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def list_low_poly_library_assets(
    category: Literal["all", "nature", "trees", "plants", "rocks", "nature_props", "vehicles"] = "all",
    search: str = "", limit: Annotated[int, Field(ge=1, le=150)] = 50,
) -> dict[str, object]:
    """Lista a biblioteca local por nome e licença. Natureza CC0 pode entrar na cena; veículos ficam para uso local autorizado."""
    return library_catalog(category, search, limit)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def list_low_poly_character_motions() -> dict[str, object]:
    """Mostra os movimentos universais embutidos e os extras do pacote Pro local."""
    included = json.loads((APP_DIR / "web" / "assets" / "universal-motions.json").read_text())
    available = pro_motions()
    return {"included": included, "local_pro_available": bool(available),
            "local_pro_count": len(available), "local_pro_motions": available,
            "model_ids": ["male", "female", "universal_male", "universal_female"],
            "note": "motion aceita os clipes incluídos no produto; os demais clipes Pro podem ser selecionados no importador."}


@mcp.tool(meta={"ui": {"visibility": ["app"]}}, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def get_low_poly_universal_asset(name: Literal["motions"]) -> dict[str, object]:
    """Entrega ao painel os clipes Pro CC0 para animar o Body-kun da cena aberta."""
    content = (APP_DIR / "web" / "assets" / "universal-animation-1.glb").read_bytes()
    return {"name": name, "data_base64": base64.b64encode(content).decode("ascii")}


@mcp.tool(meta={"ui": {"visibility": ["app"]}}, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def get_low_poly_local_vehicle_asset(asset_id: str) -> dict[str, object]:
    """Entrega ao painel local do proprietário um veículo licenciado já instalado. Não é um recurso para download."""
    content = vehicle_path(asset_id).read_bytes()
    return {"asset_id": asset_id, "data_base64": base64.b64encode(content).decode("ascii")}


@mcp.tool()
async def add_low_poly_nature_asset(
    scene_id: Slug, base_revision: Revision, asset_id: Annotated[str, Field(pattern=r"^nature:[A-Za-z0-9_]+$")],
    object_id: Slug, location: Position, project: Slug = "default",
    height_m: Annotated[float, Field(gt=0, le=30)] | None = None,
    rotation_z: float = 0, appearance: AppearanceMode | None = None,
) -> dict[str, object]:
    """Insere um modelo de natureza CC0 da biblioteca local, com materiais, em nova revisão da cena."""
    parts, source_height = await asyncio.to_thread(nature_parts, asset_id.split(":", 1)[1])
    scale = height_m / source_height if height_m else 1.0
    entry = {"id": object_id, "kind": "mesh", "location": location,
             "scale": [scale, scale, scale], "rotation_z": rotation_z, "parts": parts}
    if appearance is not None:
        entry["appearance"] = appearance
    result = await revise_low_poly_scene(scene_id, base_revision, project,
                                         upsert_objects=[ObjectChanges.model_validate(entry)], require_current=True)
    return {**result, "library_asset": asset_id, "source_license": "CC0-1.0"}


@mcp.tool()
async def add_low_poly_vehicle_asset(
    scene_id: Slug, base_revision: Revision, asset_id: str,
    object_id: Slug, location: Position, project: Slug = "default",
    scale: Annotated[float, Field(gt=0.05, le=50)] = 1.0,
    rotation_z: float = 0, appearance: AppearanceMode | None = None,
) -> dict[str, object]:
    """Insere um veículo da biblioteca licenciada local. Apenas PNG e MP4 podem ser compartilhados."""
    await asyncio.to_thread(vehicle_path, asset_id)
    entry = {"id": object_id, "kind": "library_vehicle", "library_asset": asset_id,
             "location": location, "scale": [scale, scale, scale], "rotation_z": rotation_z}
    if appearance is not None:
        entry["appearance"] = appearance
    result = await revise_low_poly_scene(scene_id, base_revision, project,
                                         upsert_objects=[ObjectChanges.model_validate(entry)], require_current=True)
    return {**result, "library_asset": asset_id, "source_license": "Awbmecreations; local only"}


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def get_low_poly_choreography_method() -> dict[str, object]:
    """Método geral de preparação/ação/consequência, identidades, instantes exatos e leitura visual. Sem alterar cenas."""
    return {**choreography_method(), "parameter_schema": ChoreographyPlan.model_json_schema()}


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def plan_low_poly_opening(parameters: OpeningParameters | None = None) -> dict[str, object]:
    """Planeja parede com vão real de porta, janela ou passagem, folha articulada opcional e índices de peças.
    Não insere objetos. Use o objeto devolvido numa criação/revisão autorizada, respeitando Clay/Color.
    Dimensões do vão são livres; portal descreve a geometria inicial, sem prometer navegação ou física."""
    result=opening_objects(parameters or OpeningParameters())
    return {**result,"object":result["object"].model_dump(mode="json"),
            "parameter_schema":OpeningParameters.model_json_schema(),"next_tool":"revise_low_poly_scene"}


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def plan_low_poly_choreography(scene_id: Slug, project: Slug = "default", plan: ChoreographyPlan | None = None) -> dict[str, object]:
    """Planeja eventos sincronizados sem publicar. Tempos em segundos do vídeo final; cues dirigem canais dos
    participantes, identidades/contagens protegem a continuidade. Sem plan, lê inventário e método para o agente
    preencher a partir do chat. Não atribua os números do exemplo original a qualquer projeto."""
    path=latest_revision(project,scene_id)
    if path is None:raise ValueError("Cena não encontrada neste projeto.")
    scene=SceneSpec.model_validate(read_json(path/"scene.json"))
    result={"project":project,"scene_id":scene_id,"base_revision":path.name,
            "duration":scene.animation.frames/scene.animation.fps,"appearance":appearance_summary(scene),
            "inventory":[{"target":"object:"+o.id,"kind":o.kind,"parts":len(o.parts),"joints":[j.id for j in o.articulations],
                          "rider_target":"rider:"+o.id if o.rider else None} for o in scene.objects],
            "camera_targets":["camera",*("camera:"+c.id for c in scene.cameras)]}
    if plan is None:
        return {**result,"status":"needs_plan","method":choreography_method(),
                "parameter_schema":ChoreographyPlan.model_json_schema(),"next_tool":"plan_low_poly_choreography"}
    record=compile_choreography(scene,plan,scene.choreography)
    staged=scene.model_copy(update={"choreography":record})
    return {**result,"status":"ready","plan":plan.model_dump(mode="json"),"timeline":event_timeline(plan,scene.animation),
            "tracks":[{"target":t.target,"keys":len(t.keys)} for t in record.tracks],
            "review":structural_review(staged),"next_tool":"configure_low_poly_choreography",
            "note":"Plano estruturalmente válido; confira no motor antes de declarar a cena pronta."}


@mcp.tool()
async def configure_low_poly_choreography(
    scene_id: Slug, base_revision: Revision, project: Slug = "default", plan: ChoreographyPlan | None = None,
    clear: bool = False, rebaseline: bool = False, identity_updates: list[ObjectChanges] | None = None,
    request: RequestText = "Configurar a coreografia dirigida pelo usuário.",
) -> dict[str, object]:
    """Publica o contrato autorizado, protegido pela revisão atual. clear retira só a sobreposição e volta à
    animação autoral. rebaseline redefine identidades aprovadas SOMENTE se o usuário pediu essa alteração;
    não use para contornar um aviso. Nenhuma trajetória ou objeto é removido silenciosamente."""
    if (plan is None)==(not clear):raise ValueError("Informe plan ou clear=true, exclusivamente.")
    if clear and rebaseline:raise ValueError("Retirar o contrato não exige redefinir identidades.")
    if identity_updates and (not rebaseline or clear):raise ValueError("Mudanças de identidade exigem plan e rebaseline=true, na mesma revisão autorizada.")
    base=revision_path(project,scene_id,base_revision)
    if latest_revision(project,scene_id)!=base:raise ValueError("A cena recebeu outra revisão. Releia a coreografia antes de aplicar.")
    scene=SceneSpec.model_validate(read_json(base/"scene.json"))
    if identity_updates:
        allowed={"kind","scale","variant","color","actor","rider","parts","vegetation","articulations","appearance"}
        edits={edit.id:edit for edit in identity_updates}
        if len(edits)!=len(identity_updates):raise ValueError("Informe cada identidade uma única vez.")
        existing={o.id for o in scene.objects}
        if set(edits)-existing:raise ValueError("Atualize apenas identidades de objetos existentes.")
        objects=[]
        for item in scene.objects:
            if item.id not in edits:objects.append(item.model_dump(mode="json"));continue
            data=edits[item.id].model_dump(mode="json",exclude_unset=True)
            if set(data)-allowed-{"id"}:raise ValueError("identity_updates aceita apenas características de identidade; dirija movimento por cues ou revisão autoral.")
            objects.append({**item.model_dump(mode="json"),**data})
        scene=SceneSpec.model_validate({**scene.model_dump(mode="json"),"objects":objects})
    scene.choreography=compile_choreography(scene,plan,scene.choreography,rebaseline=rebaseline) if plan else None
    direction=RecordedDirection(request=request,
        brief=DirectionBrief(action="revise",intent="Dirigir os acontecimentos com continuidade reproduzível.",
            change="Retirar sobreposição." if clear else "Aplicar o contrato de acontecimentos e condições de continuidade.",
            preserve="Manter objetos, câmera, trajetórias autorais, relógio e aparência.",
            check="Conferir preparação, ação e consequência nos momentos marcados."))
    result=await asyncio.to_thread(build_revision,project,scene_id,scene,base_revision,direction,
        require_current=True,capture_preview=True,allow_choreography_change=True,rebaseline_choreography=rebaseline)
    return {**result,"status":"ready" if not scene.choreography or result["choreography_review"]["status"]=="ready" else "needs_refinement"}


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def get_low_poly_choreography(scene_id: Slug, project: Slug = "default", revision: Revision | None = None) -> dict[str, object]:
    """Lê o contrato, a versão, os alvos e os momentos salvos. Sem publicar nem gerar mídia."""
    path=revision_path(project,scene_id,revision) if revision else latest_revision(project,scene_id)
    if path is None:raise ValueError("Cena não encontrada neste projeto.")
    scene=SceneSpec.model_validate(read_json(path/"scene.json"))
    return {"project":project,"scene_id":scene_id,"revision":path.name,
            "choreography":scene.choreography.model_dump(mode="json") if scene.choreography else None,
            "timeline":event_timeline(scene.choreography.plan,scene.animation) if scene.choreography else [],
            "review":describe_revision(path).get("choreography_review",structural_review(scene))}


def expected_choreography_checks(scene: SceneSpec) -> list[dict]:
    plan=scene.choreography.plan
    expected=[{"kind":"numeric_inputs"}]
    for event in plan.events:
        expected.extend({"kind":"event_moment","event_id":event.id,"phase":phase,"at":at}
            for phase,at in (("setup",event.setup_at),("action",event.at),("aftermath",event.resolve_at)))
    expected.extend({"kind":"visibility","target":r.target,"at":r.at} for r in plan.visibility)
    expected.extend({"kind":"clearance","target":r.a+" / "+r.b,"at":r.at} for r in plan.clearances)
    expected.extend({"kind":"motion","target":r.target,"start":r.start,"end":r.end} for r in plan.motions)
    rules=plan.continuity
    if rules.continuous_take:expected.extend({"kind":kind} for kind in ("continuous_camera","camera_finite","camera_direction","camera_motion","camera_clearance"))
    if rules.fixed_lens is not None:expected.append({"kind":"fixed_lens"})
    if rules.max_camera_speed is not None:expected.append({"kind":"camera_speed"})
    if rules.max_camera_turn_rate is not None:expected.append({"kind":"camera_turn"})
    if any(t.target.startswith("rider:") for t in scene.choreography.tracks):expected.append({"kind":"rider_anchors"})
    return expected


def audit_choreography_revision(path: Path, scene: SceneSpec, capture: bool = False) -> dict:
    structural=structural_review(scene)
    if not scene.choreography:return structural
    destination=path/"choreography-check"
    if destination.is_symlink():raise ValueError("A pasta de conferência não pode ser um vínculo simbólico.")
    destination.mkdir(parents=True,exist_ok=True)
    scene_hash=hashlib.sha256((path/"scene.json").read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory(prefix=".choreography-",dir=path) as temporary:
        stage=Path(temporary)
        arguments=["--spec",str(path/"scene.json"),"--out",str(stage)]
        arguments.extend(["--viewer",str(path/"scene.html")] if capture else ["--numeric"])
        try:
            engine=json.loads(run_node("check-choreography.mjs",*arguments,timeout=180))
            if (not isinstance(engine,dict) or engine.get("version")!="choreography-review/1" or engine.get("applicable") is not True
                    or engine.get("status") not in {"ready","review"}
                    or not isinstance(engine.get("checks"),list) or not engine["checks"]
                    or not isinstance(engine.get("warnings"),list) or any(not isinstance(w,str) for w in engine["warnings"])
                    or not isinstance(engine.get("captures"),list)
                    or any(not isinstance(c,dict) or type(c.get("ok")) is not bool
                           or not isinstance(c.get("kind"),str) or not isinstance(c.get("message"),str) for c in engine["checks"])):
                raise ValueError("Relatório incompleto; não há evidência suficiente para aprovar a conferência.")
            for required in expected_choreography_checks(scene):
                if not any(all(c.get(k)==v for k,v in required.items()) for c in engine["checks"]):
                    raise ValueError("A conferência omitiu um critério declarado: "+required["kind"])
            warnings=list(dict.fromkeys([*structural["warnings"],*engine["warnings"]]))
            failed=any(c["ok"] is False for c in engine["checks"])
            if engine["status"]=="review" and not warnings:warnings.append("A conferência do motor tem pontos inconclusivos; inspecione os momentos.")
            result={**engine,"status":"review" if warnings or failed or engine["status"]=="review" else "ready",
                    "checks":[*structural["checks"],*engine["checks"]],"warnings":warnings,"engine_checked":True,"visual_inspected":False}
            for item in result["captures"]:
                if not isinstance(item,dict):raise ValueError("Captura inválida no relatório.")
                name=item.get("path")
                if not isinstance(name,str) or not re.fullmatch(r"moment-[0-9]+\.png",name) or not (stage/name).is_file():
                    raise ValueError("Captura ausente ou caminho inválido no relatório.")
            moments={at for event in scene.choreography.plan.events for at in (event.setup_at,event.at,event.resolve_at)}
            moments.update(rule.at for rule in [*scene.choreography.plan.visibility,*scene.choreography.plan.clearances])
            if capture and not moments.issubset({item.get("at") for item in result["captures"]}):
                result["status"]="review"
                result["warnings"].append("Faltam capturas de momentos declarados; a leitura visual não foi comprovada.")
        except (RuntimeError,ValueError,TypeError) as exc:
            result={**structural,"status":"review","engine_checked":False,
                    "warnings":[*structural["warnings"],"Não foi possível conferir os momentos no motor: "+str(exc).splitlines()[0][:240]]}
        result["scene_hash"]=scene_hash
        lock=os.open(destination,os.O_RDONLY|os.O_DIRECTORY)
        try:
            fcntl.flock(lock,fcntl.LOCK_EX)
            if result["captures"]:
                folder="captures-"+uuid4().hex[:12]
                (destination/folder).mkdir()
                for item in result["captures"]:
                    shutil.copy2(stage/item["path"],destination/folder/item["path"])
                    item["path"]=folder+"/"+item["path"]
            elif (destination/"choreography-review.json").is_file():
                previous=read_json(destination/"choreography-review.json")
                if previous.get("scene_hash")==scene_hash:result["captures"]=previous.get("captures",[])
            # Readers always see the complete previous or complete new report, including during polling/export.
            pending=destination/(".report-"+uuid4().hex+".json")
            write_json(pending,result)
            pending.replace(destination/"choreography-review.json")
        finally:
            os.close(lock)
    return result


@mcp.tool(meta={"ui": {"visibility": ["model", "app"]}})
async def check_low_poly_choreography(
    scene_id: Slug, revision: Revision, project: Slug = "default", capture: bool = True,
) -> dict[str, object]:
    """Confere instantes, visibilidade/oclusão aproximada, tamanho, folga, lente e continuidade no motor real.
    capture grava imagens de antes/durante/depois; false faz só a análise geométrica. Não publica revisão nem
    certifica física ou beleza automaticamente. A conferência fica associada à revisão exata consultada."""
    path=revision_path(project,scene_id,revision)
    scene=SceneSpec.model_validate(read_json(path/"scene.json"))
    report=await asyncio.to_thread(audit_choreography_revision,path,scene,capture)
    return {"project":project,"scene_id":scene_id,"revision":revision,"choreography_review":report,
            "artifacts":describe_revision(path)["artifacts"]}


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def plan_low_poly_camera_move(
    request: RequestText, scene_id: Slug, project: Slug = "default", revision: Revision | None = None,
    subject_id: Slug | None = None, move: CameraMove = "auto",
    degrees: Annotated[float, Field(ge=-360, le=360, allow_inf_nan=False)] = 90,
    distance: Annotated[float, Field(ge=0, le=50, allow_inf_nan=False)] = 3,
    height: Annotated[float, Field(ge=0, le=50, allow_inf_nan=False)] = 3,
) -> dict[str, object]:
    """Planeja órbita, aproximação, subida, descida ou acompanhamento em uma única câmera.
    Preserva IDs, lente, objetos e trajetos autorais. Exige subject_id quando há vários assuntos.
    A proposta é geométrica: inspecione vãos, paredes e ritmo na prévia antes de exportar."""
    path = revision_path(project, scene_id, revision) if revision else latest_revision(project, scene_id)
    if path is None:
        raise ValueError("Cena não encontrada neste projeto.")
    scene = SceneSpec.model_validate(read_json(path / "scene.json"))
    plan = plan_camera_move(scene, request, subject_id, move, degrees=degrees, distance=distance, height=height)
    return {**plan, "project": project, "scene_id": scene_id, "base_revision": path.name,
            "next_tool": "direct_low_poly_camera_move" if plan["status"] == "ready" else None}


@mcp.tool()
async def direct_low_poly_camera_move(
    request: RequestText, scene_id: Slug, base_revision: Revision, project: Slug = "default",
    subject_id: Slug | None = None, move: CameraMove = "auto",
    degrees: Annotated[float, Field(ge=-360, le=360, allow_inf_nan=False)] = 90,
    distance: Annotated[float, Field(ge=0, le=50, allow_inf_nan=False)] = 3,
    height: Annotated[float, Field(ge=0, le=50, allow_inf_nan=False)] = 3,
) -> dict[str, object]:
    """Publica apenas o movimento da câmera planejado na revisão atual, com prévia. Se houver trajeto
    ou cues de câmera já dirigidos, pede edição manual para não apagar trabalho autoral."""
    base = revision_path(project, scene_id, base_revision)
    if latest_revision(project, scene_id) != base:
        raise ValueError("A cena recebeu outra revisão. Refaça o plano de câmera antes de aplicar.")
    scene = SceneSpec.model_validate(read_json(base / "scene.json"))
    plan = plan_camera_move(scene, request, subject_id, move, degrees=degrees, distance=distance, height=height)
    if plan["status"] != "ready":
        return {**plan, "project": project, "scene_id": scene_id, "base_revision": base_revision}
    updated = scene.model_copy(deep=True)
    camera = Camera.model_validate(plan["camera"])
    if updated.active_camera:
        for index, item in enumerate(updated.cameras):
            if item.id == updated.active_camera:
                updated.cameras[index] = item.model_copy(update={
                    "interpolation": camera.interpolation, "keyframes": camera.keyframes})
                break
    else:
        updated.camera = camera
    updated = SceneSpec.model_validate(updated.model_dump(mode="json"))
    direction = RecordedDirection(request=request, brief=DirectionBrief(
        action="revise", intent=request[:1200],
        staging=f"A câmera {plan['move']} acompanha o assunto {plan['subject_id']} no mesmo espaço.",
        cinematography="Uma câmera, lente preservada, posição e mira animadas com interpolação suave.",
        change="Alterar somente o movimento da câmera selecionada.",
        preserve="Manter todos os objetos, identidades, aparência, relógio e percursos de outros alvos.",
        check="Conferir a prévia, vãos, oclusões, ritmo e continuidade espacial ao longo da timeline."))
    result = await asyncio.to_thread(build_revision, project, scene_id, updated, base_revision, direction,
                                     require_current=True, capture_preview=True)
    return {**result, "status": "ready" if result["visual_review"]["status"] == "ready" else "needs_refinement",
            "camera_move": {key: plan[key] for key in ("move", "subject_id", "camera_id", "continuity", "warnings", "review_note")}}


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def plan_low_poly_architecture(
    request: RequestText, parameters: ArchitectureParameters | None = None,
    observed_features: Annotated[list[Annotated[str, Field(min_length=1, max_length=1200)]], Field(max_length=30)] | None = None,
) -> dict[str, object]:
    """Converte a descrição em receita arquitetônica sem publicar. Para fotos, o agente lê a imagem e envia
    observed_features; não trate uma foto sem escala como levantamento métrico. Modelos simples podem usar só
    request descritivo; modelos avançados fornecem parâmetros explícitos. Ausência de informação pede observações,
    não produz uma arquitetura genérica por adivinhação. A receita não acrescenta pessoas nem veículos."""
    return plan_architecture(request, parameters, observed_features)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def get_low_poly_architecture(scene_id: Slug, project: Slug = "default", revision: Revision | None = None) -> dict[str, object]:
    """Lê a receita arquitetônica persistida, sua versão, semente, decisões e corredores caminháveis.
    Estes corredores servem de referência espacial; a leitura não povoa a cena nem muda o trajeto da câmera."""
    path = revision_path(project, scene_id, revision) if revision else latest_revision(project, scene_id)
    if path is None:
        raise ValueError("Cena não encontrada neste projeto.")
    spec = SceneSpec.model_validate(read_json(path / "scene.json"))
    record = spec.architecture
    return {"project": project, "scene_id": scene_id, "revision": path.name,
            "recipe": record.model_dump(mode="json") if record else None,
            "review": architecture_review(spec),
            "walkable_areas": architecture_objects(record.parameters)[2] if record else [],
            "note": "Cena sem receita arquitetônica; a geometria autoral existente foi preservada." if not record else
                    "Altere os parâmetros da receita e use generate_low_poly_architecture com esta base_revision para regenerar."}


@mcp.tool()
async def generate_low_poly_architecture(
    request: RequestText, project: Slug = "default", parameters: ArchitectureParameters | None = None,
    observed_features: Annotated[list[Annotated[str, Field(min_length=1, max_length=1200)]], Field(max_length=30)] | None = None,
    name: Slug = "arquitetura-dirigida", appearance: AppearanceMode | None = None,
    scene_id: Slug | None = None, base_revision: Revision | None = None, update_camera: bool = False,
) -> dict[str, object]:
    """Gera implantação, volumes, recuos, coberturas e fachadas pelo método architecture/2, com prévia e receita
    guardadas na cena. Só use quando o usuário pedir criar/alterar arquitetura. Para foto, envie observações visuais.
    Repetir parâmetros+semente reproduz a geometria. Em revisão, leia get_low_poly_architecture e envie a receita
    ajustada: só os objetos daquela receita são regenerados; câmera/movimentos/outros elementos são preservados.
    update_camera=true troca a câmera principal somente se o diretor pedir. Appearance não respondida segue o fluxo
    Clay/Color do MCP. Não publica fora da revisão de origem e não muda cenas autorais sem receita."""
    if bool(scene_id) != bool(base_revision):
        raise ValueError("Para revisar arquitetura, informe scene_id e base_revision juntos.")
    original = None
    if scene_id:
        base = revision_path(project, scene_id, base_revision)
        if latest_revision(project, scene_id) != base:
            raise ValueError("A cena recebeu outra revisão. Leia a receita atual antes de regenerar.")
        original = SceneSpec.model_validate(read_json(base / "scene.json"))
        if original.architecture is None:
            raise ValueError("Esta cena autoral não tem receita arquitetônica. Crie uma nova cena parametrizada; nada foi substituído.")
        parameters = parameters or original.architecture.parameters
        if observed_features is None:
            observed_features = original.architecture.observed_features
    plan = plan_architecture(request, parameters, observed_features)
    if plan["status"] != "ready":
        return plan
    resolved = ArchitectureParameters.model_validate(plan["parameters"])
    spec, walkable = architecture_scene(request, resolved, observed_features, name, appearance)
    if original:
        previous = set(original.architecture.object_ids)
        existing = {o.id: o for o in original.objects}
        collision = {o.id for o in spec.objects} & (set(existing)-previous)
        if collision:
            raise ValueError("IDs da receita conflitam com outros elementos: " + ", ".join(sorted(collision)))
        for item in spec.objects:
            if appearance is None and item.id in existing:
                item.appearance = existing[item.id].appearance
        data = original.model_dump(mode="json")
        objects = [o for o in original.objects if o.id not in previous] + spec.objects
        data.update(objects=[o.model_dump(mode="json") for o in objects], architecture=spec.architecture.model_dump(mode="json"))
        live = {object_path_key(o.id) for o in objects} | {"camera", *("camera:"+c.id for c in original.cameras)}
        data["ground_paths"] = {key: path for key,path in data["ground_paths"].items() if key in live}
        if update_camera:
            data["camera"] = spec.camera.model_dump(mode="json")
        spec = SceneSpec.model_validate(data)
        spec, new_ids = prepare_insertions(spec, set(existing))
    else:
        scene_id = f"{name[:34]}-{uuid4().hex[:12]}"
        spec, new_ids = prepare_insertions(spec, set())
    direction = RecordedDirection(request=request, brief=DirectionBrief(
        action="revise" if original else "create", intent=request[:1200],
        staging="Implantação, silhueta, fachada e cobertura construídas pela receita arquitetônica.",
        form="Massas proporcionais, detalhes recorrentes por semente e IDs estáveis.",
        cinematography="Câmera preservada na revisão, salvo pedido explícito para reenquadrar.",
        change="Regenerar somente os objetos da receita arquitetônica." if original else None,
        preserve="Manter os outros objetos, câmeras, trajetórias e relógio da cena." if original else None,
        assumptions=plan["assumptions"], check="Inspecionar a prévia e conferir silhueta, proporções, vazios e luz da referência."))
    if pending := await asyncio.to_thread(stage_appearance_choice, project, scene_id, spec, new_ids, base_revision, direction, True):
        return pending
    result = await asyncio.to_thread(build_revision, project, scene_id, spec, base_revision, direction,
                                    require_current=bool(original), capture_preview=True)
    return {**result, "status": "ready" if result["visual_review"]["status"] == "ready" else "needs_refinement",
            "architecture": spec.architecture.model_dump(mode="json"), "walkable_areas": walkable,
            "next_step": "Inspecione a imagem; ajuste a receita se a referência não estiver reconhecível."}


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def plan_low_poly_crowd(scene_id: Slug, project: Slug = "default", parameters: CrowdParameters | None = None) -> dict[str, object]:
    """Planeja uma multidão reproduzível sem publicar. Reutiliza os corredores da receita arquitetônica ou exige
    areas com path XYZ e width em metros. Parâmetros: count ou density, seed, sentidos/faixas, speed_range em m/s,
    scale uniforme, minimum_spacing, edge_clearance e obstáculos circulares declarados. Confere todo o relógio da
    cena; se não couber, devolve needs_adjustment. O controle não é simulação autônoma nem substitui a inspeção visual."""
    path = latest_revision(project, scene_id)
    if path is None:
        raise ValueError("Cena não encontrada neste projeto.")
    scene = SceneSpec.model_validate(read_json(path / "scene.json"))
    plan, _ = generate_crowd(scene, parameters)
    return {**plan, "project": project, "scene_id": scene_id, "base_revision": path.name,
            "next_tool": "generate_low_poly_crowd" if plan["status"] == "ready" else "plan_low_poly_crowd"}


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def get_low_poly_crowd(scene_id: Slug, project: Slug = "default", revision: Revision | None = None) -> dict[str, object]:
    """Lê as receitas de multidão da cena. IDs de grupo permitem regenerar só aquela multidão e preservar as outras."""
    path = revision_path(project, scene_id, revision) if revision else latest_revision(project, scene_id)
    if path is None:
        raise ValueError("Cena não encontrada neste projeto.")
    scene = SceneSpec.model_validate(read_json(path / "scene.json"))
    return {"project": project, "scene_id": scene_id, "revision": path.name,
            "crowds": {key: record.model_dump(mode="json") for key, record in scene.crowds.items()}}


@mcp.tool()
async def generate_low_poly_crowd(
    request: RequestText, scene_id: Slug, base_revision: Revision, project: Slug = "default",
    parameters: CrowdParameters | None = None, appearance: AppearanceMode | None = None,
) -> dict[str, object]:
    """Publica a multidão que o diretor pediu, com Body-kuns male/female, rotas individuais e passada articulada.
    Use o plano e sua base_revision. Mesmos parâmetros, seed e relógio reproduzem a distribuição. Um id existente
    substitui só os atores daquele grupo. Preserve câmera/cenário/tempo; não force a quantidade quando o plano
    devolver needs_adjustment. Appearance segue a regra persistente ou uma resposta explícita do usuário."""
    base = revision_path(project, scene_id, base_revision)
    if latest_revision(project, scene_id) != base:
        raise ValueError("A cena recebeu outra revisão. Refaça o plano da multidão antes de aplicar.")
    scene = SceneSpec.model_validate(read_json(base / "scene.json"))
    plan, people = generate_crowd(scene, parameters)
    if people is None:
        return {**plan, "project": project, "scene_id": scene_id, "base_revision": base_revision}
    group = plan["parameters"]["id"]
    previous = scene.crowds.get(group)
    owned = set(previous.object_ids) if previous else set()
    before = {o.id: o for o in scene.objects}
    for person in people:
        person.appearance = appearance if appearance is not None else before[person.id].appearance if person.id in before else None
    scene.objects = [o for o in scene.objects if o.id not in owned] + people
    from crowd_spec import CrowdRecord
    scene.crowds[group] = CrowdRecord.model_validate(plan["record"])
    # The recipe owns its trajectories; old ground overrides must not displace its regenerated keyframes.
    scene.ground_paths = {key: value for key, value in scene.ground_paths.items() if key not in owned}
    scene = SceneSpec.model_validate(scene.model_dump(mode="json"))
    scene, new_ids = prepare_insertions(scene, set(before))
    direction = RecordedDirection(request=request, brief=DirectionBrief(action="revise",intent=request[:1200],
        change=f"Gerar {len(people)} transeuntes na multidão {group} com receita crowd/1.",
        preserve="Preservar arquitetura, câmeras, outros objetos e relógio da cena.",
        assumptions=["Circulação calculada nos corredores e obstáculos explicitamente declarados."],
        check="Conferir caminhada, sentidos, afastamentos e integração visual com o cenário."))
    if pending := await asyncio.to_thread(stage_appearance_choice, project, scene_id, scene, new_ids, base_revision, direction, True):
        return pending
    result = await asyncio.to_thread(build_revision, project, scene_id, scene, base_revision, direction,
                                    require_current=True, capture_preview=True)
    return {**result, "status": "ready" if result["visual_review"]["status"] == "ready" else "needs_refinement",
            "crowd": plan, "next_step": "Inspecione os momentos inicial, central e final e use check_low_poly_contacts para o restante da cena."}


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
        choreography_path=path/"choreography-check"/"choreography-review.json"
        state["choreography_review"]=read_json(choreography_path) if choreography_path.is_file() else None
        state["camera_cards"] = deck_state(CardStore(path.parent.parent).read(), revision_timing(path)["duration"])
        library = TrajectoryStore(path.parent.parent).read()
        state["saved_trajectories"] = {"version": library.version, "count": len(library.entries), "limit": TRAJECTORY_LIMIT}
    if path and path.name != after_revision:
        state["scene"] = read_json(path / "scene.json")
    return state


def appearance_drafts(project: str) -> AppearanceDrafts:
    return AppearanceDrafts(workspace_path(project, ".pending-appearance"))


def panel_payload(state: dict) -> dict:
    """Pack large scene specs so the widget can receive them over the MCP tunnel."""
    scene = state.get("scene")
    if scene is None:
        return state
    data = json.dumps(scene, ensure_ascii=False, separators=(",", ":")).encode()
    if len(data) < 512 * 1024:
        return state
    packed = base64.b64encode(gzip.compress(data, compresslevel=1, mtime=0)).decode("ascii")
    return {**{key: value for key, value in state.items() if key != "scene"}, "scene_gzip": packed}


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
    panel_format: bool = False,
) -> dict[str, object]:
    """Muda Clay/Color sem perder cores originais. Cena preserva exceções; all_mode muda tudo e fixa os próximos.
    future_items=ask volta a perguntar ao inserir. object_modes null faz o item seguir a cena.
    """
    respond = panel_payload if panel_format else dict
    if scene_mode is None and not object_modes and future_items is None and all_mode is None:
        raise ValueError("Escolha a aparência da cena, de um item ou a regra para novas inserções.")
    base = revision_path(project, scene_id, base_revision)
    if latest_revision(project, scene_id) != base:
        return respond({**director_state(project, scene_id), "status": "revision_conflict"})
    original = SceneSpec.model_validate(read_json(base / "scene.json"))
    scene = change_appearance(original, scene_mode=scene_mode, object_modes=object_modes,
                              future_items=future_items, all_mode=all_mode)
    try:
        result = describe_revision(base) if scene == original else await asyncio.to_thread(
            build_revision, project, scene_id, scene, base_revision, require_current=True,
        )
    except ValueError:
        if latest_revision(project, scene_id) != base:
            return respond({**director_state(project, scene_id), "status": "revision_conflict"})
        raise
    return respond(appearance_revision_state(project, scene_id, result["revision"]))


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
    return panel_payload({**director_state(project, scene_id), "follow_scene_id": scene_id})


@mcp.tool(meta={"ui": {"visibility": ["model", "app"]}})
def get_low_poly_director_state(
    project: Slug = "default", scene_id: Slug | None = None, after_revision: Revision | None = None, panel_format: bool = False,
) -> dict:
    """Consulta a composição atual e as referências anexadas ao projeto."""
    state = director_state(project, scene_id, after_revision)
    return panel_payload(state) if panel_format else state


@mcp.tool(meta={"ui": {"visibility": ["model", "app"]}})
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
    scene_data=read_json(path/"scene.json")
    if scene_data.get("name"):
        text=scene_story_prompt(SceneSpec.model_validate(scene_data))+"\n"+text
    return path, text


def prompt_download(project: str, scene_id: str, revision: str, file: Path) -> dict[str, object]:
    return {"uri": f"low-poly://exports/{project}/{scene_id}/{revision}/prompt.txt",
            "name": f"{scene_id}-{revision}-prompt.txt", "mimeType": "text/plain", "size": file.stat().st_size}


@mcp.tool(title="Gerar prompt.txt", meta={"ui": {"visibility": ["model", "app"]}})
def export_camera_prompt(scene_id: Slug, revision: Revision, project: Slug = "default") -> dict[str, object]:
    """Grava o prompt.txt com roteiro, aparência, continuidade, acontecimentos e cards incluídos, sem renderizar vídeo."""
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


DEPTH_NAMES = {"depth_preview": "depth.png", "depth_16": "depth-16.png", "depth_metadata": "depth.json", "depth_video": "depth.mp4"}


def depth_files(path: Path, variant: str) -> dict[str, Path]:
    if not re.fullmatch(r"[0-9a-f]{24}", variant):
        raise ValueError("Identificador de exportação de profundidade inválido.")
    directory = path / "depth" / variant
    if directory != directory.resolve():
        raise ValueError("O caminho de profundidade contém um vínculo simbólico.")
    files = {}
    for key, name in DEPTH_NAMES.items():
        file = directory / name
        if file != file.resolve():
            raise ValueError("O arquivo de profundidade contém um vínculo simbólico.")
        if file.is_file():
            files[key] = file
    return files


def depth_engine_hash() -> str:
    files = [APP_DIR / "scripts" / name for name in ("build-preview.mjs", "render-depth.mjs")]
    files += [APP_DIR / "package-lock.json"]
    files += sorted(file for file in (APP_DIR / "web").rglob("*") if file.suffix in {".js", ".glb"})
    digest = hashlib.sha256()
    for file in files:
        digest.update(str(file.relative_to(APP_DIR)).encode())
        digest.update(file.read_bytes())
    return digest.hexdigest()


def depth_cache_valid(path: Path, variant: str, provenance: dict) -> bool:
    files = depth_files(path, variant)
    try:
        expected = {"depth_preview", "depth_16", "depth_metadata"} | ({"depth_video"} if provenance["video"] else set())
        if not expected <= files.keys():
            return False
        metadata = read_json(files["depth_metadata"])
        if metadata.get("source") != provenance:
            return False
        return all(files[key].stat().st_size > 0 and hashlib.sha256(files[key].read_bytes()).hexdigest() == metadata["file_sha256"][key]
                   for key in expected - {"depth_metadata"})
    except (OSError, json.JSONDecodeError, KeyError, TypeError):
        return False


def render_depth_revision(path: Path, scene: SceneSpec, settings: DepthSettings, video: bool, frame: int, progress_file: Path | None = None) -> dict:
    if type(frame) is not int or not 1 <= frame <= scene.animation.frames:
        raise ValueError("Escolha um quadro existente nesta revisão.")
    if video and frame != 1:
        raise ValueError("Vídeo de profundidade usa a animação inteira e o quadro 1 como prévia. Use video=false para outro quadro.")
    provenance = {"version": "depth-export/1", "scene_sha256": hashlib.sha256((path / "scene.json").read_bytes()).hexdigest(),
                  "engine_sha256": depth_engine_hash(), "settings": settings.model_dump(mode="json"), "video": video, "frame": frame}
    variant = hashlib.sha256(json.dumps(provenance, sort_keys=True).encode()).hexdigest()[:24]
    destination = path / "depth"
    if destination != destination.resolve():
        raise ValueError("O caminho de profundidade contém um vínculo simbólico.")
    destination.mkdir(exist_ok=True)
    expected = {"depth_preview", "depth_16", "depth_metadata"} | ({"depth_video"} if video else set())
    files = depth_files(path, variant)
    if not depth_cache_valid(path, variant, provenance):
        with tempfile.TemporaryDirectory(prefix=".depth-", dir=path) as temporary:
            stage = Path(temporary)
            # Historical viewers lack depth hooks: rebuild from the immutable specification, never overwrite them.
            run_node("build-preview.mjs", "--spec", str(path / "scene.json"), "--out", str(stage), timeout=90)
            output = stage / "render"
            arguments = ["--input", str(stage / "scene.html"), "--out", str(output), "--frame", str(frame),
                         "--near", str(settings.near), "--far", str(settings.far), "--glass", settings.glass]
            arguments.append("--invert" if settings.invert else "--no-invert")
            if video:
                arguments.append("--video")
            if progress_file:
                arguments.extend(["--progress", str(progress_file)])
            run_node("render-depth.mjs", *arguments, timeout=int(os.environ.get("LOW_POLY_RENDER_TIMEOUT_SECONDS", "900")))
            if any(not (output / DEPTH_NAMES[key]).is_file() or not (output / DEPTH_NAMES[key]).stat().st_size for key in expected):
                raise RuntimeError("A captura de profundidade terminou com arquivos faltando.")
            metadata = read_json(output / "depth.json")
            if metadata.get("bit_depth") != 16 or metadata.get("encoding") != "linear-view-z-uint16":
                raise RuntimeError("A captura não confirmou o mapa geométrico de 16 bits.")
            expected_metadata = {**settings.model_dump(mode="json"), "width": scene.width, "height": scene.height, "frame": frame}
            if any(metadata.get(key) != value for key, value in expected_metadata.items()):
                raise RuntimeError("A captura não confirmou a faixa, o quadro e os parâmetros solicitados.")
            header = (output / "depth-16.png").read_bytes()[:26]
            if (header[:8] != b"\x89PNG\r\n\x1a\n" or header[24:] != bytes([16, 0])
                    or int.from_bytes(header[16:20], "big") != scene.width or int.from_bytes(header[20:24], "big") != scene.height):
                raise RuntimeError("O arquivo de dados precisa ser um PNG cinza de 16 bits nas dimensões da cena.")
            metadata["source"] = provenance
            metadata["file_sha256"] = {key: hashlib.sha256((output / DEPTH_NAMES[key]).read_bytes()).hexdigest()
                                       for key in expected - {"depth_metadata"}}
            metadata["inspection"] = "Dados da geometria visível; fidelidade à referência e qualidade da arquitetura exigem inspeção visual."
            write_json(output / "depth.json", metadata)
            lock = os.open(destination, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX)
                if not depth_cache_valid(path, variant, provenance):
                    backup = stage / "replaced"
                    if (destination / variant).exists():
                        (destination / variant).rename(backup)
                    try:
                        output.rename(destination / variant)
                    except OSError:
                        if backup.exists():
                            backup.rename(destination / variant)
                        raise
            finally:
                os.close(lock)
    index = destination / "latest.json"
    if index != index.resolve():
        raise ValueError("O índice de profundidade contém um vínculo simbólico.")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix=".latest-", dir=destination, delete=False) as handle:
        json.dump({"variant": variant}, handle)
        pending = Path(handle.name)
    try:
        pending.replace(index)
    finally:
        pending.unlink(missing_ok=True)
    return {"variant": variant, "depth_metadata": read_json(destination / variant / "depth.json")}


def exported_depth_file(project: str, scene_id: str, revision: str, variant: str, name: str) -> Path:
    project = TypeAdapter(Slug).validate_python(project)
    scene_id = TypeAdapter(Slug).validate_python(scene_id)
    revision = TypeAdapter(Revision).validate_python(revision)
    if name not in DEPTH_NAMES.values():
        raise ValueError("Arquivo de profundidade não reconhecido.")
    files = depth_files(revision_path(project, scene_id, revision), variant)
    file = next((file for file in files.values() if file.name == name), None)
    if file is None:
        raise ValueError("Este arquivo de profundidade ainda não foi exportado.")
    return file


@mcp.resource("low-poly://depth/{project}/{scene_id}/{revision}/{variant}/depth-16.png", mime_type="image/png")
def read_depth_16(project: Slug, scene_id: Slug, revision: Revision, variant: str) -> bytes:
    return exported_depth_file(project, scene_id, revision, variant, "depth-16.png").read_bytes()


@mcp.resource("low-poly://depth/{project}/{scene_id}/{revision}/{variant}/depth.png", mime_type="image/png")
def read_depth_preview(project: Slug, scene_id: Slug, revision: Revision, variant: str) -> bytes:
    return exported_depth_file(project, scene_id, revision, variant, "depth.png").read_bytes()


@mcp.resource("low-poly://depth/{project}/{scene_id}/{revision}/{variant}/depth.mp4", mime_type="video/mp4")
def read_depth_video(project: Slug, scene_id: Slug, revision: Revision, variant: str) -> bytes:
    return exported_depth_file(project, scene_id, revision, variant, "depth.mp4").read_bytes()


@mcp.tool(title="Exportar profundidade", meta={"ui": {"visibility": ["model", "app"]}})
async def export_low_poly_depth(
    scene_id: Slug, revision: Revision, project: Slug = "default", video: bool = False,
    frame: Annotated[int, Field(ge=1, le=1800, strict=True)] = 1,
    near: Annotated[float, Field(ge=.06, lt=210)] | None = None,
    far: Annotated[float, Field(gt=.06, le=210)] | None = None,
    invert: bool | None = None, glass: Literal["surface", "ignore"] | None = None,
) -> dict:
    """Exporta a profundidade geométrica da câmera ativa sem alterar a revisão ou a aparência.
    PNG 16 bits preserva dados lineares de Z na câmera; PNG/MP4 8 bits são prévias. Perto é branco salvo invert.
    near/far em metros usam uma faixa fixa por animação (clipping 0,06–210 m). glass=ignore ignora somente
    malhas explicitamente marcadas depth_role=glass; não adivinha vidro por cor. Use frente/lateral/oblíqua
    para conferir volumes; o mapa sozinho não aprova fidelidade. Video exige frame=1 e exporta o clipe inteiro."""
    path = revision_path(project, scene_id, revision)
    scene = SceneSpec.model_validate(read_json(path / "scene.json"))
    data = (scene.depth or DepthSettings()).model_dump(mode="json")
    data.update({key: value for key, value in {"near": near, "far": far, "invert": invert, "glass": glass}.items() if value is not None})
    result = await asyncio.to_thread(render_depth_revision, path, scene, DepthSettings.model_validate(data), video, frame)
    files = depth_files(path, result["variant"])
    file = files["depth_video" if video else "depth_16"]
    return {"project": project, "scene_id": scene_id, "revision": revision, **result,
            "artifacts": {key: artifact(value) for key, value in files.items()},
            "download": {"uri": f"low-poly://depth/{project}/{scene_id}/{revision}/{result['variant']}/{file.name}",
                         "name": f"{scene_id}-{revision}-{file.name}", "mimeType": "video/mp4" if video else "image/png", "size": file.stat().st_size}}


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
    """Captura os quadros da revisão e grava PNG e MP4. Com vídeo, grava o roteiro completo e cards no prompt.txt.
    Use video=false para obter só o PNG."""
    path = revision_path(project, scene_id, revision)
    scene_data=read_json(path/"scene.json")
    if scene_data.get("choreography"):
        await asyncio.to_thread(audit_choreography_revision,path,SceneSpec.model_validate(scene_data),True)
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


CHAT_MIME_EXTENSIONS = {"image/png": "png", "video/mp4": "mp4", "application/zip": "zip", "text/html": "html",
                        "application/json": "json", "text/plain": "txt"}


def chat_downloads(path: Path, project: str, scene_id: str, revision: str, archive: bool = False) -> dict:
    entries = collect_artifacts(path)
    if archive:
        entries["project-zip"] = archive_revision(path)
    downloads = []
    for identifier, entry in entries.items():
        extension = CHAT_MIME_EXTENSIONS[entry["mimeType"]]
        item = {"artifact_id": identifier, "uri": f"low-poly://files/{project}/{scene_id}/{revision}/{identifier}.{extension}",
                "name": entry["name"], "mimeType": entry["mimeType"], "size": entry["size"]}
        if os.environ.get("LOW_POLY_HTTP_PUBLIC_URL") and os.environ.get("LOW_POLY_HTTP_TOKEN"):
            item["download_url"] = sign_download(os.environ["LOW_POLY_HTTP_PUBLIC_URL"], os.environ["LOW_POLY_HTTP_TOKEN"],
                                                 project, scene_id, revision, identifier)
        downloads.append(item)
    return {"project": project, "scene_id": scene_id, "revision": revision, "downloads": downloads}


def chat_result(data: dict, image_bytes: bytes | None = None) -> CallToolResult:
    contents = [TextContent(type="text", text=json.dumps(data, ensure_ascii=False))]
    if image_bytes:
        # Vision preview is bounded; the original data/image remains available through its resource.
        with Image.open(io.BytesIO(image_bytes)) as picture:
            picture.thumbnail((1280, 720))
            buffer = io.BytesIO()
            picture.convert("RGB").save(buffer, format="PNG")
        contents.append(ImageContent(type="image", data=base64.b64encode(buffer.getvalue()).decode(), mimeType="image/png"))
    contents.extend(ResourceLink(type="resource_link", **{key: value for key, value in item.items() if key not in {"artifact_id", "download_url"}})
                    for item in data.get("downloads", []))
    return CallToolResult(content=contents, structuredContent=data)


def register_chat_resource(mime: str, extension: str) -> None:
    @mcp.resource(f"low-poly://files/{{project}}/{{scene_id}}/{{revision}}/{{artifact_id}}.{extension}",
                  name="low-poly-chat-" + extension, mime_type=mime)
    def read_chat_resource(project: Slug, scene_id: Slug, revision: Revision, artifact_id: Slug) -> bytes:
        path = revision_path(project, scene_id, revision)
        entry = get_artifact(path, artifact_id)
        if entry["mimeType"] != mime:
            raise ValueError("O tipo do arquivo não corresponde ao recurso solicitado.")
        return read_artifact(path, artifact_id)


for _mime, _extension in CHAT_MIME_EXTENSIONS.items():
    register_chat_resource(_mime, _extension)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
async def get_low_poly_downloads(scene_id: Slug, revision: Revision, project: Slug = "default", include_project: bool = False) -> CallToolResult:
    """Entrega arquivos da revisão como anexos MCP para o Chat: HTML, PNG, MP4, prompt e profundidade existentes.
    include_project cria um ZIP portável desta revisão, sem outras cenas, credenciais ou arquivos internos.
    Não promete um arquivo ainda não renderizado; para vídeo use start_low_poly_render e consulte seu job."""
    path = revision_path(project, scene_id, revision)
    data = await asyncio.to_thread(chat_downloads, path, project, scene_id, revision, include_project)
    return chat_result(data)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
async def read_low_poly_artifact(scene_id: Slug, revision: Revision, artifact_id: Slug, project: Slug = "default") -> CallToolResult:
    """Lê um arquivo identificado por get_low_poly_downloads. PNG volta como imagem; demais arquivos como anexo.
    Aceita somente identificadores da revisão, nunca caminhos de arquivo. O ZIP é montado ao pedir project-zip."""
    path = revision_path(project, scene_id, revision)
    entry = await asyncio.to_thread(get_artifact, path, artifact_id)
    data = await asyncio.to_thread(chat_downloads, path, project, scene_id, revision, artifact_id == "project-zip")
    data["downloads"] = [item for item in data["downloads"] if item["artifact_id"] == artifact_id]
    image_bytes = await asyncio.to_thread(read_artifact, path, artifact_id) if entry["mimeType"] == "image/png" else None
    return chat_result(data, image_bytes)


def render_chat_revision(path: Path, scene: SceneSpec, mode: str, frame: int, video: bool = False, progress_file: Path | None = None) -> Path:
    if mode not in {"color", "clay"} or type(frame) is not int or not 1 <= frame <= scene.animation.frames:
        raise ValueError("Modo ou quadro de prévia inválido.")
    if video and frame != 1:
        raise ValueError("Vídeo usa a animação completa e quadro 1; exporte outro quadro como imagem.")
    provenance = {"source": hashlib.sha256((path / "scene.json").read_bytes()).hexdigest(), "mode": mode,
                  "frame": frame, "video": video, "engine": depth_engine_hash(),
                  "capture": hashlib.sha256((APP_DIR / "scripts" / "render.mjs").read_bytes()).hexdigest()}
    key = hashlib.sha256(json.dumps(provenance, sort_keys=True).encode()).hexdigest()[:24]
    parent = path / "chat-preview"
    if parent != parent.resolve():
        raise ValueError("A pasta de prévia não pode ser um vínculo simbólico.")
    parent.mkdir(exist_ok=True)
    target = parent / key
    if target != target.resolve():
        raise ValueError("A prévia não pode ser um vínculo simbólico.")
    names = ["preview.png", "scene.mp4"] if video else ["preview.png"]
    for name in names:
        if target / name != (target / name).resolve():
            raise ValueError("A prévia não pode conter vínculos simbólicos.")
    if not all((target / name).is_file() and (target / name).stat().st_size > 0 for name in names):
        with tempfile.TemporaryDirectory(prefix=".chat-preview-", dir=path) as temporary:
            stage = Path(temporary)
            run_node("build-preview.mjs", "--spec", str(path / "scene.json"), "--out", str(stage), timeout=90)
            output = stage / "capture"
            args = ["--input", str(stage / "scene.html"), "--out", str(output), "--frame", str(frame), "--mode", mode]
            if video:
                args.append("--video")
            if progress_file:
                args.extend(["--progress", str(progress_file)])
            run_node("render.mjs", *args, timeout=int(os.environ.get("LOW_POLY_RENDER_TIMEOUT_SECONDS", "900")))
            if not all((output / name).is_file() for name in names):
                raise RuntimeError("A captura do Chat terminou sem os arquivos solicitados.")
            write_json(output / "config.json", provenance)
            lock = os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX)
                if not target.exists():
                    output.rename(target)
                elif not all((target / name).is_file() for name in names):
                    raise RuntimeError("Prévia incompleta; não foi substituída uma exportação existente.")
            finally:
                os.close(lock)
    return target


def chat_depth_settings(scene: SceneSpec, near=None, far=None, invert=None, glass=None) -> DepthSettings:
    data = (scene.depth or DepthSettings()).model_dump(mode="json")
    data.update({key: value for key, value in {"near": near, "far": far, "invert": invert, "glass": glass}.items() if value is not None})
    return DepthSettings.model_validate(data)


@mcp.tool()
async def preview_low_poly_scene(
    scene_id: Slug, revision: Revision, project: Slug = "default",
    frame: Annotated[int, Field(ge=1, le=1800, strict=True)] = 1, mode: Literal["color", "clay", "depth"] = "color",
    near: Annotated[float, Field(ge=.06, lt=210)] | None = None, far: Annotated[float, Field(gt=.06, le=210)] | None = None,
    invert: bool | None = None, glass: Literal["surface", "ignore"] | None = None,
) -> CallToolResult:
    """Mostra um quadro na própria conversa, com imagem e anexo. Color respeita a aparência autoral;
    Clay/Profundidade são inspeções temporárias. Não abre painel nem muda a revisão. Para MP4 use o job assíncrono."""
    path = revision_path(project, scene_id, revision)
    scene = SceneSpec.model_validate(read_json(path / "scene.json"))
    if mode == "depth":
        result = await asyncio.to_thread(render_depth_revision, path, scene, chat_depth_settings(scene, near, far, invert, glass), False, frame)
        identifier = "depth-preview-" + result["variant"]
    else:
        target = await asyncio.to_thread(render_chat_revision, path, scene, mode, frame)
        identifier = "chat-preview-" + target.name
    data = await asyncio.to_thread(chat_downloads, path, project, scene_id, revision)
    data.update(frame=frame, mode=mode)
    data["downloads"] = [item for item in data["downloads"] if item["artifact_id"] == identifier]
    return chat_result(data, await asyncio.to_thread(read_artifact, path, identifier))


@mcp.tool()
async def start_low_poly_render(
    scene_id: Slug, revision: Revision, project: Slug = "default", output: Literal["color", "clay", "depth"] = "color",
    video: bool = True, frame: Annotated[int, Field(ge=1, le=1800, strict=True)] = 1,
    near: Annotated[float, Field(ge=.06, lt=210)] | None = None, far: Annotated[float, Field(gt=.06, le=210)] | None = None,
    invert: bool | None = None, glass: Literal["surface", "ignore"] | None = None,
) -> dict:
    """Inicia uma renderização e devolve job_id imediatamente, sem ocupar a chamada do Chat até o fim.
    Consulte get_low_poly_render_job com os mesmos projeto/cena/revisão. Pedidos iguais em execução reutilizam o job.
    A revisão é imutável; o trabalho não exporta uma edição posterior. Vídeo completo exige frame=1.
    O processo continua entre mensagens enquanto o servidor/contêiner permanecer disponível."""
    path = revision_path(project, scene_id, revision)
    scene = SceneSpec.model_validate(read_json(path / "scene.json"))
    if frame > scene.animation.frames or video and frame != 1:
        raise ValueError("Escolha um quadro da cena; para vídeo completo use frame=1.")
    settings = chat_depth_settings(scene, near, far, invert, glass)
    arguments = {"project": project, "scene_id": scene_id, "revision": revision, "output": output, "video": video, "frame": frame,
                 **(settings.model_dump(mode="json") if output == "depth" else {})}
    return await asyncio.to_thread(JobStore(workspace()).start, path, arguments)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
async def get_low_poly_render_job(scene_id: Slug, revision: Revision, job_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")], project: Slug = "default") -> CallToolResult:
    """Consulta andamento real, erro ou arquivos de um job desta revisão. Não inicia outro render nem muda a cena.
    Se o servidor/contêiner foi encerrado, um trabalho interrompido é informado como tal, sem afirmar sucesso."""
    path = revision_path(project, scene_id, revision)
    data = await asyncio.to_thread(JobStore(workspace()).get, path, job_id)
    if data["status"] == "succeeded":
        wanted = {item["artifact_id"] for item in data.get("result", {}).get("downloads", [])}
        fresh = await asyncio.to_thread(chat_downloads, path, project, scene_id, revision)
        data["downloads"] = [item for item in fresh["downloads"] if item["artifact_id"] in wanted]
        data["result"]["downloads"] = data["downloads"]
    return chat_result(data)


def perform_render_job(arguments: dict, progress) -> dict:
    project, scene_id, revision = (arguments[key] for key in ("project", "scene_id", "revision"))
    path = revision_path(project, scene_id, revision)
    scene = SceneSpec.model_validate(read_json(path / "scene.json"))
    progress_file = Path(arguments["_progress_file"]) if arguments.get("_progress_file") else None
    if progress_file and (progress_file != progress_file.resolve() or progress_file.parent.parent != path / "jobs" or progress_file.name != "progress.json"):
        raise ValueError("Caminho de andamento inválido.")
    progress({"phase": "preparing", "percent": 1})
    if scene.choreography:
        audit_choreography_revision(path, scene, False)
    if arguments["output"] == "depth":
        result = render_depth_revision(path, scene, chat_depth_settings(scene, **{k: arguments.get(k) for k in ("near", "far", "invert", "glass")}),
                                       arguments["video"], arguments["frame"], progress_file)
        wanted = {"depth-preview-" + result["variant"], "depth-16-" + result["variant"], "depth-metadata-" + result["variant"], "depth-video-" + result["variant"]}
    else:
        target = render_chat_revision(path, scene, arguments["output"], arguments["frame"], arguments["video"], progress_file)
        _, prompt = prompt_for_revision(project, scene_id, revision)
        write_prompt(target, prompt)
        wanted = {"chat-preview-" + target.name, "chat-video-" + target.name, "chat-prompt-" + target.name}
    progress({"phase": "publishing", "percent": 99})
    data = chat_downloads(path, project, scene_id, revision)
    data["downloads"] = [item for item in data["downloads"] if item["artifact_id"] in wanted]
    return data


def main():
    result = update_checker.check()
    mcp._lowlevel_server.instructions = startup_notice(result) + "\n" + (mcp.instructions or "")
    mcp.run()


if __name__ == "__main__":
    main()
