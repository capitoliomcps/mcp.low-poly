"""Offline, read-only help for people and MCP clients directing a low-poly scene."""

from copy import deepcopy
from typing import Literal


HelpTopic = Literal["start", "environment", "trajectory", "cameras", "appearance", "export", "updates", "troubleshooting"]

_TOPICS = {
    "updates": {
        "title": "Verificar atualização",
        "summary": "Confira a versão disponível e leia o que mudou antes de atualizar.",
        "steps": [
            "Ao conectar, o MCP consulta a última release estável no GitHub. Quando houver uma versão nova, o agente informa as versões e pergunta “Tem atualização, posso instalar?”.",
            "Peça para conferir atualizações a qualquer momento. Use force=true para refazer a consulta sem esperar o cache de 15 minutos.",
            "Pergunte o que mudou para ler as notas instaladas ou disponíveis. A instalação ocorre quando você autoriza a atualização.",
            "Se a consulta estiver indisponível, continue o trabalho. Para desativar as consultas, configure LOW_POLY_UPDATE_CHECK=0 no .env e reconecte o MCP.",
        ],
        "examples": ["Confira se há atualização do LOW POLY DIRECTOR.", "O que mudou na última atualização?"],
        "tools": ["check_low_poly_updates", "get_low_poly_update_notes"],
        "next": {"topic": "start", "action": "Continue a direção com a versão instalada ou autorize a atualização apresentada."},
    },
    "start": {
        "title": "Começar pelo chat",
        "summary": "Descreva o que deve aparecer e acompanhe a primeira composição no painel.",
        "steps": [
            "Peça para abrir o LOW POLY DIRECTOR e informe o nome do projeto, se já tiver um.",
            "Antes da primeira cena, clique no nome do projeto e em Escolher pasta para definir onde salvar. Confira o caminho e confirme Começar projeto. Projetos existentes mantêm sua pasta.",
            "Diga o assunto, a ação e a impressão que o plano deve causar. O MCP compõe rua urbana, Manhattanhenge, vila costeira ou terreiro da caatinga, mostra uma prévia e devolve uma revisão visual. Para outro assunto, informe os elementos centrais ou modele sua forma autoral.",
            "Continue dirigindo a mesma cena pelo chat. Identificadores dos objetos e revisões permitem corrigir apenas o ponto indicado.",
            "Quando quiser discutir primeiro, diga “só planeje”. A proposta fica no chat até você pedir a criação.",
        ],
        "examples": [
            "Abra o LOW POLY DIRECTOR no projeto vitrine. Crie uma pequena loja de cerâmica, com uma mesa junto à janela e luz lateral suave.",
            "Só planeje como mostrar uma folha seca atravessando um corredor vazio.",
        ],
        "tools": ["open_low_poly_director", "plan_low_poly_direction", "compose_low_poly_scene", "create_low_poly_scene", "revise_low_poly_scene"],
        "next": {"topic": "environment", "action": "Descreva o ambiente ou anexe uma referência."},
    },
    "environment": {
        "title": "Construir o ambiente",
        "summary": "Combine descrição, imagens e correções no visor para dar forma ao lugar.",
        "steps": [
            "Descreva formas, escala, materiais e luz que importam para o plano. O assunto pode ser arquitetura, produto, paisagem, personagem ou outra ideia.",
            "Em Referências, escolha Ambiente e adicione PNG, JPEG ou WebP de até 5 MiB. Você também pode enviar a imagem no chat.",
            "Diga quais aspectos da imagem devem orientar a cena, como a luz, a disposição ou o desenho de uma fachada. O modelo lê a referência antes de interpretá-la.",
            "Confira a composição que aparece e faça correções pelo chat, como alargar o corredor ou reduzir uma parede. Uma nova revisão aparece no painel.",
        ],
        "examples": [
            "Use esta foto para a disposição das janelas. O ambiente tem paredes de pedra e uma única mesa de madeira.",
            "Abra mais o corredor central e mantenha a janela e a câmera onde estão.",
        ],
        "tools": ["get_low_poly_reference", "plan_low_poly_direction", "revise_low_poly_scene", "get_low_poly_scene"],
        "next": {"topic": "trajectory", "action": "Defina o que se move e por onde passa."},
    },
    "trajectory": {
        "title": "Traçar um percurso",
        "summary": "Desenhe o movimento na planta do próprio ambiente ou forneça um esboço como referência.",
        "steps": [
            "No monitor, abra Trajetória. A vista de cima mostra o ambiente e as câmeras.",
            "Em Trajetória de, escolha uma câmera, personagem ou objeto existente. Arraste para desenhar ou marque pontos com cliques.",
            "Arraste um ponto para ajustar a rota. Use a roda do mouse para aproximar, Mão para deslocar a planta e Centralizar para reenquadrar o percurso; Shift mais arrasto continua como atalho. Redesenhar limpa o traço em edição e Cancelar retorna ao plano.",
            "Escolha Reta ou Curva Bézier. Na curva, arraste as alças de cada ponto: Suave alinha as duas, Canto permite quina. Desfazer e Refazer (Cmd/Ctrl+Z) voltam um gesto de cada vez.",
            "Use Cena para ensaiar o rascunho em 3D com reprodução e barra de tempo. Nada é gravado até Aplicar. Para câmeras, Olhar para o trajeto faz a câmera girar com a curva.",
            "Na trajetória de uma câmera, cada ponto vira um marcador C1, C2... Clique em um marcador para dirigir aquele momento: giro e inclinação locais (com Olhar para o trajeto) e altura Y em metros, para descer num rasante sob o batente de uma porta e nivelar dentro da casa. Nivelar ponto zera só o olhar; Zerar Y zera só a altura.",
            "Trajetória inicial: o primeiro traço de cada câmera ou objeto fica guardado no histórico da cena. Se o percurso for mudando até perder o formato, Voltar à inicial põe esse primeiro traço em ensaio e Aplicar volta a ele. Sem traço volta ao movimento original, de antes de qualquer desenho.",
            "Salve até 10 trajetos com nome por cena para comparar versões. Carregar põe o trajeto em ensaio; ele só é publicado ao Aplicar.",
            "Clique em Aplicar percurso e reproduza a cena. O desenho controla o deslocamento no chão. Altura, orientação e os demais atributos dirigidos anteriormente continuam na animação.",
            "Para enviar um desenho externo, escolha o tipo de referência Trajetória e escreva uma legenda que identifique as câmeras e o sentido das setas. O modelo consulta a imagem e o inventário da cena para interpretar o esboço.",
        ],
        "examples": [
            "A câmera B segue a linha azul. A seta vermelha mostra o percurso da personagem até a porta.",
            "Mantenha o percurso desenhado e faça a câmera subir apenas no final.",
        ],
        "tools": ["get_low_poly_trajectory", "get_low_poly_reference", "apply_low_poly_path", "list_low_poly_trajectories",
                  "save_low_poly_trajectory", "restore_low_poly_trajectory", "get_low_poly_initial_trajectory",
                  "reset_low_poly_trajectory", "revise_low_poly_scene"],
        "next": {"topic": "cameras", "action": "Confira a câmera ativa e o enquadramento ao longo do percurso."},
    },
    "cameras": {
        "title": "Dirigir as câmeras",
        "summary": "Mantenha alternativas de câmera na cena e escolha pelo chat qual delas filma o plano.",
        "steps": [
            "Veja na Ficha da cena a quantidade de câmeras e qual está ativa. A câmera principal existe mesmo quando o enquadramento foi definido automaticamente.",
            "Peça pelo chat para criar uma câmera com nome, posição e direção do olhar. Informe o que precisa permanecer visível e a sensação desejada.",
            "Peça para usar a câmera escolhida. As alternativas continuam disponíveis na cena e cada uma pode receber seu próprio percurso.",
            "Reproduza e percorra a barra de tempo. Confira a silhueta do assunto, a distância aos objetos e o instante decisivo da ação.",
        ],
        "examples": [
            "Adicione uma câmera B baixa, junto à janela, olhando para a mesa. Use essa câmera no plano.",
            "Quantas câmeras existem? Mostre de onde parte a câmera B e para onde ela vai.",
        ],
        "tools": ["get_low_poly_trajectory", "get_low_poly_scene", "revise_low_poly_scene", "apply_low_poly_path"],
        "next": {"topic": "export", "action": "Peça a imagem ou o clipe quando o plano estiver pronto."},
    },
    "appearance": {
        "title": "Escolher Clay e Color",
        "summary": "Dirija a aparência da cena e de cada elemento, preservando as cores originais.",
        "steps": [
            "No painel Aparência, escolha Clay ou Color para a cena. Elementos que seguem a cena recebem esse modo; escolhas individuais permanecem.",
            "Escolha um elemento na lista e use Color para destacá-lo em uma cena Clay, ou Clay para neutralizá-lo. Seguir a cena remove a escolha individual.",
            "A regra inicial de novos elementos é Perguntar ao inserir. Responda Clay ou Color para cada novo item; o rascunho conserva a geometria enquanto aguarda a escolha.",
            "Tudo Clay ou Tudo Color aplica à cena inteira, remove escolhas individuais e mantém o mesmo modo nas próximas inserções. Para voltar às perguntas, selecione Perguntar ao inserir em Novos elementos.",
            "Você também pode orientar pelo chat: deixe o cenário em Clay e só o carro em Color. Mudar de aparência preserva geometria, câmera, animação e cores autorais para recuperá-las depois.",
        ],
        "examples": [
            "Deixe a cena em Clay e mantenha a moto em Color.",
            "Daqui para frente, tudo Color.",
            "Volte a perguntar Clay ou Color ao inserir cada elemento.",
        ],
        "tools": ["get_low_poly_appearance", "set_low_poly_appearance", "resolve_low_poly_appearance"],
        "next": {"topic": "export", "action": "Confira o resultado no visor e exporte a revisão escolhida."},
    },
    "export": {
        "title": "Exportar uma referência",
        "summary": "Grave um PNG ou um MP4 da revisão escolhida para usar como referência visual.",
        "steps": [
            "Confira o início, o momento decisivo e o final na reprodução. A exportação usa a câmera ativa e a revisão indicada.",
            "No painel, clique em Exportar MP4 junto aos controles de reprodução. Aguarde a mensagem MP4 pronto. O local do arquivo aparece abaixo; Baixar MP4 fica disponível quando o aplicativo oferece downloads.",
            "Peça um PNG para uma imagem do primeiro quadro, ou um MP4 para o clipe completo. Diga a duração e o formato desejados para que o modelo ajuste a cena antes de exportar.",
            "O exportador captura os quadros no navegador e codifica MP4 H.264 sem áudio. A duração é o número de quadros dividido pela cadência.",
            "Use o arquivo entregue como referência em uma IA de vídeo que aceite esse tipo de entrada. Cada revisão conserva seus próprios arquivos.",
        ],
        "examples": [
            "Exporte cinco segundos em 1280 por 720 para servir de referência ao movimento de câmera.",
            "Quero apenas uma imagem da composição inicial desta revisão.",
        ],
        "tools": ["get_low_poly_scene", "revise_low_poly_scene", "export_low_poly_scene"],
        "next": {"topic": "start", "action": "Continue a direção na mesma cena ou abra outro projeto."},
    },
    "troubleshooting": {
        "title": "Resolver uma dificuldade",
        "summary": "Verifique a conexão, o projeto e as dependências antes de repetir uma operação.",
        "steps": [
            "Se o painel ficar em Reconectando, confira se o cliente mantém o MCP conectado. Reabra o painel com o mesmo projeto da conversa.",
            "Se a cena esperada não aparecer, consulte list_low_poly_scenes e escolha o projeto e a revisão corretos.",
            "Se uma trajetória informar que há outra revisão, espere a atualização do painel, confira o traço sobre a cena atual e aplique novamente.",
            "Se a exportação falhar, peça o diagnóstico de instalação. Node.js, Chromium e FFmpeg precisam estar disponíveis no ambiente que executa o MCP.",
            "Se o cliente oferecer apenas texto, continue pelo chat. O modelo pode consultar o esquema, criar revisões e entregar o HTML e os arquivos exportados.",
        ],
        "examples": [
            "Confira a instalação e me diga qual dependência precisa de ajuste.",
            "O painel está em outro projeto. Liste minhas cenas deste projeto e abra a revisão mais recente.",
        ],
        "tools": ["get_low_poly_status", "list_low_poly_scenes", "open_low_poly_director", "get_low_poly_capabilities"],
        "next": {"topic": "start", "action": "Retome a cena após corrigir o ponto indicado."},
    },
}


def guided_help(topic: HelpTopic = "start") -> dict[str, object]:
    """Return a compact section, readable in text-only clients and structured clients."""
    if topic not in _TOPICS:
        raise ValueError("Escolha um tópico disponível na ajuda.")
    result = {"topic": topic, **deepcopy(_TOPICS[topic])}
    result["topics"] = [{"topic": key, "title": value["title"]} for key, value in _TOPICS.items()]
    paragraphs = [result["title"], result["summary"]]
    paragraphs.extend(f"{index}. {step}" for index, step in enumerate(result["steps"], 1))
    paragraphs.extend(f"“{example}”" for example in result["examples"])
    paragraphs.append(result["next"]["action"])
    result["guide"] = "\n\n".join(paragraphs)
    return result


def help_document() -> str:
    return "\n\n".join(guided_help(topic)["guide"] for topic in _TOPICS)
