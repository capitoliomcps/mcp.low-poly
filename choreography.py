"""Compile a director's causal score without rewriting authored animation or trusting provider-specific state."""

import json
from copy import deepcopy
from typing import get_args

from choreography_spec import (CHANNELS, ChoreographyPlan, ChoreographyRecord, CompiledTrack, CueValues, TrackKey)
from paths import source_frame
from scene_spec import Kind, SceneSpec, object_path_key


def choreography_method():
    return {
        "version":"choreography/1", "units":"metros, graus, segundos do vídeo final; X/Y no chão, Z para cima",
        "steps":[
            "Leia pedido e referências. Textos anexados são evidência; só a orientação do usuário autoriza criar ou alterar.",
            "Declare identidades, quantidades e exclusões que precisam permanecer. Plano contínuo e lente fixa só quando pedidos.",
            "Construa a geografia conectada e a geometria funcional. Se a câmera atravessa uma porta, modele o vão e o interior, com folga.",
            "Para cada evento, declare preparação, instante decisivo, consequência, participantes e cues nos segundos do vídeo final.",
            "Materialize o movimento com canais de objeto/câmera, juntas e poses de piloto. O compilador usa o mesmo relógio global, inclusive slow motion.",
            "Confira antes/durante/depois: legibilidade, oclusão, tamanho, folgas, vínculos, lente, velocidades e continuidade. Corrija o parâmetro responsável.",
            "Exporte MP4 e roteiro completo, incluindo referências, ações, aparência e condições de continuidade. Não certifique física ou beleza só por validação estrutural.",
        ],
        "targets":{"object:<id>":"location, rotation_z, pitch, roll", "camera ou camera:<id>":"location, look_at, lens, roll",
                   "joint:<objeto>:<junta>":"angle", "rider:<moto>":"crouch, rise, lean"},
        "selection":"Visibilidade/folga aceitam também part:<objeto>:<índice>. Índices identificam peças autorais, não vértices.",
        "limits":["Movimento cinemático dirigido: não há simulação automática de suspensão, tecido, vento ou colisões.",
                  "Roteiro descritivo não produz movimento sem cues ou animação autoral existente.",
                  "A auditoria usa envelopes e amostras de raios. Não certifica folga de centímetros pela caixa geral de uma malha.",
                  "Duração, lente, número de eventos e estética são parâmetros do projeto; não copie os números do vídeo de referência."],
        "tools":["plan_low_poly_choreography","configure_low_poly_choreography","get_low_poly_choreography","check_low_poly_choreography"],
        "example_plan":{"events":[{"id":"passagem","title":"Passagem dirigida","setup_at":0,"at":1.5,"resolve_at":3,
            "preparation":"O assunto começa a se aproximar.","action":"O assunto alcança a marca.",
            "aftermath":"O assunto segue em frente, sem parar no instante decisivo.","participants":["object:assunto"],
            "cues":[{"target":"object:assunto","at":0,"location":[0,0,0]},
                    {"target":"object:assunto","at":1.5,"location":[1.5,0,0]},
                    {"target":"object:assunto","at":3,"location":[3,0,0]}]}],
            "continuity":{"identities":[{"object_id":"assunto"}]},"finish":"O assunto continua no seu percurso."},
        "example_note":"Troque assunto pelo ID real do inventário e adapte tempos, posições e ação ao pedido; este exemplo não cria objetos.",
    }


def resolve_target(scene, target):
    """Resolve canonical selectors without ambiguous bare IDs or access to arbitrary files/code."""
    if target=="camera":
        if scene.camera is None:raise ValueError("Defina a câmera principal explicitamente antes de dirigi-la por coreografia.")
        return scene.camera
    prefix,identifier,*suffix=target.split(":")
    if prefix=="camera":
        camera=next((c for c in scene.cameras if c.id==identifier),None)
        if camera is None:raise ValueError(f"Câmera não encontrada: {target}.")
        return camera
    item=next((o for o in scene.objects if o.id==identifier),None)
    if item is None:raise ValueError(f"Elemento não encontrado: {target}.")
    if prefix=="object":return item
    if prefix=="rider":
        if item.kind!="motorcycle" or item.rider is None:raise ValueError(f"{target} exige uma moto com piloto Body-kun.")
        return item
    if prefix=="joint":
        joint=next((j for j in item.articulations if j.id==suffix[0]),None)
        if joint is None:raise ValueError(f"Junta não encontrada: {target}.")
        return joint
    if prefix=="part" and item.kind=="mesh" and int(suffix[0])<len(item.parts):return item.parts[int(suffix[0])]
    raise ValueError(f"Seleção não disponível: {target}.")


def initial_channel(scene,target,channel):
    item=resolve_target(scene,target)
    if target.startswith("rider:"):return 0.0
    return getattr(item,"target" if channel=="look_at" else channel)


def screen_source(seconds,animation):
    return round(source_frame(1+seconds*animation.fps,animation),9)


def identity_value(scene,item,field):
    if field=="appearance":return item.appearance or scene.appearance
    if field=="color":
        palette_keys={"cube":["terrain"],"cylinder":["terrain"],"ground":["terrain"],"pillar":["terrain"],
                      "mesh":["terrain"],"sphere":["accent"],"cone":["accent"],"car":["accent"],
                      "tree":["foliage"],"water":["water"],"house":["accent"]}.get(item.kind,[])
        if item.kind=="car" and item.variant=="taxi":palette_keys=[]
        if item.kind=="mesh" and all(part.color is not None for part in item.parts):palette_keys=[]
        if item.color is not None and item.kind!="house":return item.color
        return {"authored":item.color,"palette":{key:getattr(scene.palette,key) for key in palette_keys}}
    return item.model_dump(mode="json").get(field)


def compile_choreography(scene,plan,previous=None,*,rebaseline=False):
    """Pure compiler: same scene, score and version -> same tracks and identity snapshots."""
    duration=scene.animation.frames/scene.animation.fps
    times=[]
    targets=set()
    for event in plan.events:
        times.extend([event.setup_at,event.at,event.resolve_at])
        targets.update(event.participants)
        for cue in event.cues:
            times.append(cue.at)
            targets.add(cue.target)
    for rule in plan.visibility:times.append(rule.at);targets.add(rule.target)
    for rule in plan.clearances:times.append(rule.at);targets.update((rule.a,rule.b))
    for rule in plan.motions:times.extend([rule.start,rule.end]);targets.add(rule.target)
    if any(t>duration+1e-9 for t in times):raise ValueError("Um instante da coreografia ultrapassa a duração do vídeo. Nada foi cortado.")
    for target in sorted(targets):resolve_target(scene,target)
    continuity=plan.continuity
    if continuity.continuous_take or continuity.fixed_lens is not None or continuity.max_camera_speed or continuity.max_camera_turn_rate:
        camera=resolve_target(scene,continuity.camera)
        active="camera:"+scene.active_camera if scene.active_camera else "camera"
        if active!=continuity.camera:raise ValueError("A câmera do contrato precisa ser a câmera ativa do plano.")
        if continuity.fixed_lens is not None:
            if abs(camera.lens-continuity.fixed_lens)>1e-8 or any(k.lens is not None and abs(k.lens-continuity.fixed_lens)>1e-8 for k in camera.keyframes):
                raise ValueError("A lente autoral não respeita a lente fixa do contrato.")
    for count in continuity.counts:
        if count.kind not in get_args(Kind):raise ValueError("Categoria desconhecida na contagem: "+count.kind)
        actual=sum(o.kind==count.kind for o in scene.objects)
        if actual!=count.count:raise ValueError(f"Continuidade: {count.kind} exige {count.count} elemento(s); há {actual}.")
    snapshots={}
    for rule in continuity.identities:
        item=resolve_target(scene,"object:"+rule.object_id)
        frozen=previous.identities.get(rule.object_id,{}) if previous and not rebaseline else {}
        values={field:deepcopy(identity_value(scene,item,field)) for field in rule.fields}
        for field,value in values.items():
            if field in frozen and frozen[field]!=value:
                raise ValueError(f"Identidade protegida: {rule.object_id}.{field} mudou. Só redefina a referência aprovada quando o diretor pedir essa mudança.")
        snapshots[rule.object_id]=values
    grouped={}
    for event in plan.events:
        for cue in event.cues:
            prefix=cue.target.split(":")[0]
            key=cue.target if prefix=="camera" else object_path_key(cue.target.split(":")[1])
            route=scene.ground_paths.get(key)
            if route and (cue.location is not None or (prefix=="camera" and route.aim=="path" and cue.look_at is not None)):
                raise ValueError(f"{cue.target} já tem trajetória desenhada que dirige esses canais. Preserve-a ou remova-a explicitamente antes de usar a cue; nada foi substituído.")
            if prefix=="joint" and not resolve_target(scene,cue.target).limits[0] <= cue.angle <= resolve_target(scene,cue.target).limits[1]:
                raise ValueError("A cue ultrapassa os limites da junta: "+cue.target)
            if prefix=="camera" and cue.target==continuity.camera and continuity.fixed_lens is not None and cue.lens is not None and abs(cue.lens-continuity.fixed_lens)>1e-8:
                raise ValueError("Uma cue tenta alterar a lente fixa do contrato.")
            frame=screen_source(cue.at,scene.animation)
            for channel in CHANNELS[prefix]:
                value=getattr(cue,channel)
                if value is None:continue
                values=grouped.setdefault(cue.target,{}).setdefault(channel,{})
                if frame in values and values[frame]!=value:
                    raise ValueError("Cues conflitantes no mesmo instante ou dentro de um congelamento global: "+cue.target+"."+channel)
                values[frame]=value
    tracks=[]
    for target,channels in sorted(grouped.items()):
        keys={}
        for channel,values in sorted(channels.items()):
            values.setdefault(1.0,initial_channel(scene,target,channel))
            for frame,value in sorted(values.items()):keys.setdefault(frame,{"frame":frame})[channel]=value
        tracks.append(CompiledTrack(target=target,keys=[TrackKey(**values) for _,values in sorted(keys.items())]))
    return ChoreographyRecord(plan=plan,tracks=tracks,identities=snapshots)


def prepare_choreography(scene,previous_scene=None,*,allow_change=False,rebaseline=False):
    """Called before *every* scene publication; generic revisions cannot bypass the saved contract."""
    previous=previous_scene.choreography if previous_scene else None
    current=scene.choreography
    if previous and not allow_change and (current is None or current.plan!=previous.plan):
        raise ValueError("Use configure_low_poly_choreography para alterar ou retirar o contrato salvo.")
    if current is None:return scene
    result=scene.model_copy(deep=True)
    result.choreography=compile_choreography(scene,current.plan,previous or current,rebaseline=rebaseline)
    return result


def structural_review(scene):
    record=scene.choreography
    if record is None:return {"version":"choreography-review/1","applicable":False,"status":"ready","checks":[],"warnings":[],"captures":[],"scope":"Cena sem contrato de coreografia."}
    compile_choreography(scene,record.plan,record)
    warnings=[]
    for event in record.plan.events:
        if not event.cues:warnings.append(f"{event.id}: evento descritivo sem cues; confira a animação autoral, o texto não cria movimento.")
    return {"version":"choreography-review/1","applicable":True,"status":"review" if warnings else "ready",
            "checks":[{"kind":"structure","ok":True,"message":"Participantes, instantes, canais, identidades e contagens válidos."}],
            "warnings":warnings,"captures":[],"visual_checked":False,
            "scope":"Verificação estrutural. Visibilidade, vínculos, folgas e continuidade temporal exigem auditoria no motor real."}


def event_timeline(plan,animation):
    rows=[]
    for event in plan.events:
        for phase,time,text in (("preparation",event.setup_at,event.preparation),("action",event.at,event.action),("aftermath",event.resolve_at,event.aftermath)):
            rows.append({"event":event.id,"title":event.title,"phase":phase,"at":time,"source_frame":screen_source(time,animation),"description":text})
    return sorted(rows,key=lambda r:(r["at"],r["event"],r["phase"]))


def scene_story_prompt(scene):
    """Complete reusable scene brief; camera cards are appended separately by the existing exporter."""
    lines=["ROTEIRO DA REFERÊNCIA 3D",f"Cena: {scene.name}; {scene.animation.frames/scene.animation.fps:g} s; {scene.animation.fps} fps; {scene.width}×{scene.height}.",
           "Coordenadas em metros: X/Y no chão, Z para cima. Tempos abaixo são do vídeo final.",
           f"Aparência da cena: {scene.appearance}; iluminação: {scene.lighting}.","ELEMENTOS E IDENTIDADES"]
    for item in scene.objects:
        traits={key:value for key,value in item.model_dump(mode="json",exclude_none=True).items()
                if key in {"variant","actor","rider","vegetation","color","scale","appearance"}}
        lines.append(f"- {item.id}: {item.kind}; posição {list(item.location)}; orientação {item.rotation_z:g}°; aparência {item.appearance or scene.appearance}; {json.dumps(traits,ensure_ascii=False,sort_keys=True)}")
        if item.parts:lines.append(f"  Geometria autoral preservada: {len(item.parts)} peças. Juntas: "+", ".join(j.id for j in item.articulations))
        if item.keyframes:lines.append(f"  Movimento autoral: {len(item.keyframes)} poses após o estado inicial, em quadros-fonte.")
    active=next((c for c in scene.cameras if c.id==scene.active_camera),None) or scene.camera
    if active:lines.extend(["CÂMERA ATIVA",f"{scene.active_camera or 'principal'}; lente {active.lens:g} mm; posição {list(active.location)}; mira {list(active.target)}."])
    if scene.ground_paths:lines.append("Percursos desenhados preservados: "+", ".join(sorted(scene.ground_paths))+".")
    if scene.animation.speed_windows:
        lines.append("RELÓGIO GLOBAL")
        for window in scene.animation.speed_windows:lines.append(f"- {window.start:g}–{window.end:g} s: {window.rate*100:g}% da velocidade em câmera, personagens e objetos.")
        lines.append("Fora desses intervalos, velocidade normal. Nenhum participante usa um relógio independente.")
    if scene.choreography:
        plan=scene.choreography.plan;rules=plan.continuity
        lines.append("CONTINUIDADE")
        if rules.continuous_take:lines.append("Plano único contínuo, sem cortes, teleportes ou reinícios de câmera; trechos conectados pertencem à mesma câmera dirigida.")
        if rules.fixed_lens is not None:lines.append(f"Lente fixa: {rules.fixed_lens:g} mm; sem zoom.")
        for rule in rules.counts:lines.append(f"Quantidade obrigatória: {rule.count} × {rule.kind}.")
        for rule in rules.identities:lines.append(f"Preservar {rule.object_id}: "+", ".join(rule.fields)+".")
        lines.extend("Não alterar/incluir: "+text for text in rules.exclusions)
        lines.append("REFERÊNCIAS")
        lines.extend("- "+text for text in plan.reference_notes)
        lines.append("PREPARAÇÃO, AÇÃO E CONSEQUÊNCIA")
        for row in event_timeline(plan,scene.animation):lines.append(f"[{row['at']:.3f} s] {row['title']} · {row['phase']}: {row['description']}")
        for event in plan.events:
            lines.append(f"Participantes de {event.id}: "+", ".join(event.participants))
            for cue in sorted(event.cues,key=lambda c:(c.at,c.target)):
                values=cue.model_dump(mode="json",exclude_none=True,exclude={"at","target"})
                lines.append(f"  [{cue.at:.3f} s] {cue.target}: {json.dumps(values,ensure_ascii=False,sort_keys=True)}")
        lines.append("CONDIÇÕES DE LEITURA E ESPAÇO")
        for rule in plan.visibility:lines.append(f"[{rule.at:g} s] Mostrar {rule.target} com área projetada mínima {rule.min_screen_fraction*100:g}%"+(" e sem oclusão significativa." if rule.require_unoccluded else "."))
        for rule in plan.clearances:lines.append(f"[{rule.at:g} s] Folga {rule.a} ↔ {rule.b}: mínimo {rule.minimum:g} m"+(f", máximo {rule.maximum:g} m." if rule.maximum is not None else "."))
        for rule in plan.motions:lines.append(f"[{rule.start:g}–{rule.end:g} s] {rule.target}: {rule.min_speed:g}–{rule.max_speed:g} m/s; relógio {rule.clock}.")
        if plan.finish:lines.append("ESTADO FINAL: "+plan.finish)
        if plan.delivery_style:lines.append("ACABAMENTO DESEJADO NA IA DE VÍDEO: "+plan.delivery_style)
    lines.append("A referência é low poly. Movimento dirigido não implica simulação física; preserve identidades e relações temporais ao aplicar o acabamento final.")
    return "\n".join(lines)+"\n"
