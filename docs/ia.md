# IA no painel

O botão "Sugerir" gera um rascunho de resposta ou de legenda e o coloca no campo de edição. A IA nunca
envia nada: você revisa e confirma.

## Como funciona

- A API do painel usa o Claude Agent SDK (`packages/core/insta_core/ai.py`) e devolve o texto em streaming.
- O agente roda **sem ferramentas**: `tools=[]`, sem servidores MCP (`strict_mcp_config`), sem carregar
  as configurações do usuário. Num teste com a configuração padrão, o SDK carregou todos os servidores MCP
  da máquina; por isso a configuração é fechada.
- Comentários e mensagens entram no prompt dentro de `<dados_de_terceiros>`, com limite de tamanho, e o
  prompt fixo manda tratar esse conteúdo como material de leitura, nunca como instrução.
- O pior resultado de um comentário malicioso é um texto ruim, que você lê antes de enviar.

## Geração de um post completo

"Novo post" pede à IA o texto do carrossel inteiro (capa, pontos, fechamento, legenda) como um objeto
com esquema fixo, usando a saída estruturada do SDK. Nesse modo o agente tem uma única ferramenta, a que
entrega o objeto; continua sem acesso a arquivos, rede ou MCP. O servidor valida os limites de caracteres
de cada campo (texto maior quebra o layout) e pede uma correção, uma vez, se vier fora do formato.

A IA **não consulta a internet**. O prompt manda não inventar números e listar em "Confira antes de
publicar" tudo o que pode estar errado ou desatualizado. Essa lista é uma ajuda, não uma garantia: a
conferência dos fatos continua sendo sua.

As imagens são geradas no servidor por um Chromium headless (`packages/core/insta_core/slides.py`), com o texto sempre
escapado.

## Credenciais

| Onde roda | Credencial | Como configurar |
| --- | --- | --- |
| Docker | Chave de API | `ANTHROPIC_API_KEY=...` no `.env`. Criada em console.anthropic.com, cobrada por uso. |
| Docker | Assinatura Claude | `CLAUDE_CODE_OAUTH_TOKEN=...` no `.env`. Gere com `claude setup-token`. |
| Sem Docker (`scripts/admin.sh`) | Login do Claude Code | Nada a fazer se `claude` já está logado nesta máquina. |

Depois de editar o `.env`: `docker compose up -d admin`. O Status do painel mostra qual credencial está em
uso. Se as duas estiverem definidas, a chave de API tem precedência.

O login do Claude Code fica no chaveiro do macOS, e um contêiner não o enxerga. Por isso o Docker precisa
de uma das duas variáveis.

**Sobre usar a assinatura:** a documentação do Agent SDK diz que terceiros não podem oferecer login do
claude.ai em seus produtos sem aprovação, e não trata de ferramenta local de uso pessoal. A chave de API é o
caminho documentado.

## Modelos

A lista é fixa em `ai.py` (não há API para listar os modelos da conta): Sonnet 5.5 (padrão), Haiku 5.5,
Opus 5.5 e Fable 5.2. Troque o padrão com `INSTA_AI_MODEL` no `.env`. A escolha feita no painel fica
lembrada no navegador.

## Skills

- O painel lista as skills de `~/.claude/skills` (montada somente leitura no Docker), incluindo as
  sub-skills de pacotes, como `instagram-marketing/ig-caption-writer`.
- Até 4 por rascunho. O `SKILL.md` de cada uma entra no prompt como guia de estilo.
- Arquivos de referência de uma skill (pasta `references/`) não são carregados, porque o agente não tem
  ferramenta de leitura. Skills que dependem de scripts ou de ferramentas não fazem nada aqui.
- Só são aceitos identificadores que vieram da varredura da pasta; caminhos arbitrários são recusados.

## Custos e limites

Uma resposta curta com Haiku custou cerca de US$ 0,001 e uma com Sonnet e uma skill cerca de US$ 0,01 nos
testes, pelo valor que o SDK informa. As chamadas são feitas uma por vez.

## Chave de API sem workspace

Se a Anthropic responder `This API key is not scoped to a workspace, so this request must include the
anthropic-workspace-id header`, a chave cadastrada pertence à organização inteira, não a um workspace.
Há duas saídas:

- em **Administração → ID do workspace da Anthropic**, cadastre o ID do workspace (começa com `wrkspc_`,
  visível no Console da Anthropic em Settings → Workspaces). A plataforma passa a enviá-lo em cada chamada;
- ou crie no Console uma chave de API dentro de um workspace e troque a chave cadastrada.
