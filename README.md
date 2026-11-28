# LOW POLY DIRECTOR

**v0.3.0** · [Instalar e começar](AJUDA_INSTALACAO.md) · [Notas da versão](RELEASE_NOTES.md)

MCP local para dirigir cenas 3D low poly no chat, acompanhar a composição em um painel e exportar clipes de referência para IAs de vídeo. A cena é desenhada com Three.js e reproduzida em HTML. O FFmpeg codifica a captura do navegador em MP4.

## Direção no chat e painel lateral

Com o MCP cadastrado, peça **“Abra o LOW POLY DIRECTOR”** para ver o projeto na lateral. Você pode discutir uma ideia, pedir um plano ou mandar compor a cena. Ao autorizar a criação, o modelo publica a primeira composição assim que a intenção e a disposição dos elementos estiverem claras. Continue orientando pelo chat para ajustar ambiente, formas, câmera e ação na mesma cena. Cada revisão aparece no painel, que consulta o projeto a cada segundo. Use a barra de tempo para conferir o movimento enquanto trabalha.

Clique no nome do projeto para escolher o nome e **onde salvar** antes da primeira cena. Use **Escolher pasta**, navegue até o local desejado e confirme **Usar esta pasta**. O painel mostra o caminho completo da pasta que será criada. Cenas, referências e exportações ficam juntas nesse local. Projetos existentes conservam sua pasta.

Em **Aparência**, escolha **Clay** ou **Color** para a cena e para cada elemento. Uma cena em Clay pode manter objetos selecionados em Color. A regra inicial é **Perguntar ao inserir**: cada novo elemento aguarda sua escolha, pelo chat ou pelo painel, antes de aparecer. **Tudo Clay** ou **Tudo Color** aplica à cena inteira e mantém a regra nas próximas inserções. As cores originais ficam salvas para alternar os modos sem reconstruir a modelagem. A aparência funciona com qualquer iluminação e também é respeitada nos PNGs e MP4s.

O painel está registrado como aba da conversa nos clientes que oferecem a extensão de painéis MCP. Na instalação do Codex com o recurso experimental, `codex features enable enable_mcp_apps` habilita o suporte. O cliente decide como posicionar a tela e quando carregar uma configuração nova. A aba **LOW POLY DIRECTOR** pode ser aberta também no seletor de painéis da conversa, quando o cliente oferece esse acesso. [Documentação dos painéis da conversa](https://developers.openai.com/plugins/build/extensions).

Anexe PNG, JPEG ou WebP de até 5 MiB em **Referências**, pelo botão ou arrastando o arquivo. Escolha **Ambiente** para orientar a aparência do lugar ou **Trajetória** para indicar deslocamento, câmeras e direção do olhar. Em Trajetória, acrescente uma legenda, como “a câmera B segue a linha azul e olha para a porta”. O modelo recupera a imagem e a legenda para interpretar o desenho no contexto da conversa. Também é possível enviar a imagem no próprio chat. Assim que o agente criar ou ajustar a cena, a interpretação aparece no visor 3D.

No monitor, abra **Trajetória** para desenhar sobre uma vista de cima do próprio ambiente. Escolha a câmera, personagem ou objeto que vai percorrer o caminho e arraste ou marque pontos com cliques. Use a roda do mouse para aproximar a planta e **Shift + arrasto** para deslocá-la. Você pode arrastar pontos de uma rota existente, **Redesenhar**, **Cancelar** ou **Aplicar percurso**. Ao aplicar, a trajetória vira movimento na cena e pode ser conferida com a reprodução e a barra de tempo. O traço define o percurso no chão. A altura e os demais ajustes continuam disponíveis pelo chat.

A ficha mostra quantas câmeras existem e qual está ativa. Peça pelo chat para adicionar câmeras com nome ou escolher qual delas filma o plano. A cena guarda as alternativas em `cameras` e a escolha em `active_camera`; a câmera principal permanece disponível. Cada câmera pode ter seu próprio percurso.

> Abra o LOW POLY DIRECTOR no projeto “curta”. Use o meu rascunho para montar uma rua com dois carros e uma moto. Quero ver primeiro a composição. Depois faça a câmera sair de trás da moto e subir quando ela mudar de faixa. Exporte sete segundos de referência.

## Como o modelo interpreta a direção

O modelo de IA conectado interpreta a fala à luz da conversa. A ferramenta `plan_low_poly_direction` guia essa leitura e funciona apenas como consulta. O único argumento obrigatório é `request`, que recebe a fala literal. Para trabalhar com o que está na tela, o modelo informa o mesmo `project` do painel e pode indicar `scene_id` e `base_revision`. O argumento opcional `brief` reúne a interpretação e aceita preenchimento parcial ou completo.

O modelo identifica o que você quer fazer agora. As opções são conversar (`discuss`), planejar (`plan`), abrir o painel (`open`), inspecionar (`inspect`), criar (`create`), revisar (`revise`) e exportar (`export`). Se o modelo começar só pela fala, a ferramenta indica os próximos campos a preencher. Ele pode seguir as orientações por etapas ou entregar a leitura completa em uma chamada. O método distingue exigências e escolhas criativas, relaciona cada escolha a um efeito visível e recupera o contexto relevante da revisão.

Por exemplo, **“Por enquanto só planeje como mostrar que uma semente é levada pelo vento”** pede uma proposta. Uma leitura possível usa um talo imóvel como referência e mantém a semente de perfil ao se desprender. Mais tarde, **“Crie essa cena”** autoriza a composição. Já **“Só atrase a rajada em um segundo”** pede uma revisão pontual da ação, preservando o desenho da semente e o enquadramento.

Ao criar ou revisar, o modelo pode passar o objeto `direction` devolvido pelo plano para `create_low_poly_scene` ou `revise_low_poly_scene`. A direção fica registrada naquela revisão e pode ser consultada com `get_low_poly_scene`.

Uma direção parcial já pode produzir a composição inicial no visor. O modelo registra esse passe e continua refinando a mesma cena com as orientações seguintes. Pedidos como “só planeje” terminam na proposta no chat.

## Cena e exportação

- **Geometria.** Monte o assunto de cada projeto em peças facetadas do tipo `mesh`. Cada peça usa vértices locais, faces convexas ordenadas e material próprio, com cor, rugosidade, metal e emissão. A cena também pode usar ambientes e objetos prontos como ponto de partida.
- **Figuras.** As versões masculinas e femininas do Body-kun do PREVIS-DIRECTOR estão disponíveis como `actor` e como `rider` sobre a moto. A versão do painel usa malhas otimizadas para WebGL com a hierarquia original do rig.
- **Direção.** Posição, escala, inclinação (`pitch` e `roll`), sombra, luz, mira e lente. A câmera e os objetos aceitam interpolação suave. Use rotação de câmera, profundidade de campo e foco no assunto para mostrar a silhueta e destacar a ação.
- **Tempo.** A pose inicial corresponde ao quadro-fonte 1. Os keyframes usam quadros-fonte crescentes. Cada janela de velocidade tem início e fim em segundos do clipe final e altera o relógio de todos os objetos e da câmera. O MP4 mantém a duração `frames / fps`.
- **Coordenadas.** X e Y ficam no chão. Z aponta para cima. A rotação é em graus em torno de Z. A frente dos veículos aponta para +X no ângulo zero.
- **Arquivos.** Cada mudança cria uma nova revisão com JSON de cena e HTML offline. A exportação gera PNG e MP4 H.264, com pixels `yuv420p` e sem áudio. O MP4 é o arquivo a fornecer como referência a uma IA de vídeo compatível.
- **Exportar pelo painel.** Clique em **Exportar MP4**, junto à reprodução. A exportação usa a revisão exibida no momento do clique e permite continuar trabalhando. Ao terminar, o painel informa o local salvo e oferece **Baixar MP4** nos aplicativos que permitem downloads.

Os rascunhos orientam o agente na composição e permanecem disponíveis para revisão. O exemplo urbano mostra uma carenagem facetada, rodas vazadas, piloto, tráfego e um andaime na lateral da rua. O observatório aplica o mesmo motor a uma arquitetura costeira feita com malhas próprias da cena.

[Análise dos textos exibidos no vídeo](VIDEO-REFERENCE.md) · [Cena urbana](examples/cidade-em-movimento.json) · [Observatório costeiro](examples/observatorio-das-mares.json)

## Instalação local

Use Python 3.11 ou superior, Node.js 22 ou superior e FFmpeg com H.264. Execute na pasta do projeto.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
npm ci
npx playwright install chromium
```

Cadastre uma vez no Codex com os caminhos absolutos. Se necessário, informe o caminho do Node.js e do FFmpeg usando `--env LOW_POLY_NODE=…` e `--env LOW_POLY_FFMPEG=…` antes de `--`.

```sh
codex mcp add low-poly-director -- '/CAMINHO/LOW-POLY/.venv/bin/python' '/CAMINHO/LOW-POLY/server.py'
```

O exportador prefere o Chromium do Playwright. Também aceita o navegador indicado em `LOW_POLY_CHROMIUM_PATH`. Na instalação local, o servidor grava em `LOW-POLY/output`. Use `LOW_POLY_WORKSPACE_DIR` para escolher outro local.

## Docker

Copie `.env.example` para `.env` se o arquivo ainda não existir. Crie a pasta de saídas antes de iniciar o serviço. Configure `LOW_POLY_OUTPUT_DIR` com o caminho absoluto dessa pasta para receber links do host. No Linux, use o UID e o GID do dono da pasta em `LOW_POLY_UID` e `LOW_POLY_GID`. [Modelo de configuração do MCP](mcp.docker.example.json).

Para disponibilizar outra pasta no seletor usando Docker, informe seu caminho absoluto em `LOW_POLY_PROJECTS_DIR` no `.env` e recrie a conexão. Essa pasta é montada em `/projects`. O painel apresenta o caminho correspondente no host. Na instalação local, o seletor oferece a pasta de trabalho, a pasta pessoal e os volumes disponíveis. `LOW_POLY_PROJECT_ROOTS` permite configurar uma lista JSON de locais adicionais, por exemplo `[{"path":"/projects","public_path":"/caminho/no/host"}]`; no Docker, esses locais também precisam estar montados.

```sh
mkdir -p output
docker compose --env-file .env build low-poly
```

A conexão inicial consulta a última release estável do GitHub, publicamente. A composição e a captura usam as dependências de renderização e os arquivos do projeto. O `.env` e a pasta de saídas ficam fora do contexto de build.

## Verificar atualizações

Ao conectar o MCP, o agente recebe o resultado da consulta de versão. Se houver uma release mais recente, ele informa a versão disponível e pergunta **“Tem atualização, posso instalar?”**. A consulta fica em cache por 15 minutos. Uma falha de rede mantém o trabalho disponível e pode ser consultada novamente.

Peça **“Confira se há atualização do LOW POLY DIRECTOR”** para consultar manualmente, ou **“O que mudou na última atualização?”** para ler as notas instaladas. A consulta também está disponível no recurso `low-poly://updates`.

Use `LOW_POLY_UPDATE_CHECK=0` no `.env` para desativar as consultas. A instalação de uma atualização ocorre após autorização do usuário.

## Ferramentas MCP

| Ferramenta | Finalidade |
| --- | --- |
| `get_low_poly_help` | Oferece ajuda guiada sobre início, ambiente, trajetória, câmeras, Clay/Color, exportação e problemas. |
| `get_low_poly_status` | Confere versão, dependências e acesso à pasta de cenas e apresenta correções. |
| `check_low_poly_updates` | Compara a versão instalada com a última release estável. Use `force=true` para consultar novamente. |
| `get_low_poly_update_notes` | Entrega as notas da versão instalada ou da release disponível. |
| `plan_low_poly_direction` | Orienta a interpretação do pedido e a próxima ação, com preenchimento guiado ou completo. |
| `open_low_poly_director` | Abre a interface e acompanha o projeto ou a cena indicada. |
| `get_low_poly_project_location`, `configure_low_poly_project` | Consultam e escolhem a pasta de um projeto antes da primeira cena. |
| `get_low_poly_capabilities` | Consulta o esquema de cena e o exemplo pronto. |
| `get_low_poly_example` | Abre o roteiro 3D completo de um exemplo pelo nome. |
| `create_low_poly_scene` | Compõe uma cena inicial e salva uma revisão. |
| `revise_low_poly_scene` | Atualiza luz, câmera, tempo ou objetos de uma revisão identificada. |
| `get_low_poly_scene`, `list_low_poly_scenes` | Recuperam a cena editável e o histórico do projeto. |
| `get_low_poly_reference` | Entrega o rascunho como imagem para o agente inspecionar. |
| `get_low_poly_trajectory` | Consulta as câmeras, a câmera ativa, os percursos e as referências de Trajetória. |
| `apply_low_poly_path` | Aplica um percurso desenhado à câmera, personagem ou objeto da revisão indicada. |
| `get_low_poly_appearance` | Consulta a aparência da cena, as escolhas individuais, a regra de novas inserções e os itens aguardando resposta. |
| `set_low_poly_appearance` | Altera a cena, elementos por ID ou a regra Clay/Color, protegendo a revisão atual. |
| `resolve_low_poly_appearance` | Responde às escolhas pendentes e publica o rascunho pronto sem gerar os objetos novamente. |
| `export_low_poly_scene` | Gera o MP4 e seu primeiro quadro. Use `video=false` para apenas o PNG. |

O projeto é um identificador informado na conversa e visto no painel. Cada revisão vive em `<pasta-do-projeto>/<cena>/revisions/<revisão>/`. O local padrão continua sendo `output/<projeto>`. O exportador reaproveita saídas concluídas da mesma revisão. O registro `.projects.json` na pasta de trabalho mantém a localização dos projetos entre conexões.
