# Roteiro

O projeto está virando uma plataforma SaaS de gestão de conteúdo acelerada por IA: várias organizações,
várias contas, tudo configurável pela interface. Decisões já tomadas: clientes como usuários (dados
isolados por organização), hospedagem na Azure, login com Google, Microsoft, Meta e e-mail e senha, e
serviços separados por responsabilidade com um banco só.

| Fase | Entrega | Estado |
| --- | --- | --- |
| 0 | Controle de versão, monorepo, uma imagem por serviço | Concluída |
| 1 | Organizações e papéis, login local, área de administração, segredos cifrados, auditoria | Concluída (login com Google, Microsoft e Meta fica para quando houver URL fixa) |
| 2 | Várias contas do Instagram conectadas por OAuth, webhooks roteados por conta | Concluída (tema visual por conta ficou para a fase de marca) |
| 3 | Dashboard de métricas (contas, posts e agentes) | Concluída (histórico por post ficou de fora; as métricas por post seguem em Publicados) |
| 4 | Vários provedores de IA (Anthropic, OpenAI, Google) com chaves por organização | A fazer |
| 5 | RAG: base de conhecimento por organização, usada pelos agentes e na geração de posts | A fazer |
| 6 | MCP: ferramentas externas por agente, com aprovação humana para as que escrevem | A fazer |
| 7 | Gestão de leads: contatos unificados, funil, qualificação pelos agentes | A fazer |
| 8 | WhatsApp (API Cloud da Meta) como segundo canal de mensagens | A fazer |
| 9 | Azure: Container Apps, PostgreSQL gerenciado, Blob Storage, Key Vault, CI/CD | A fazer |

## Princípios que não mudam

- A IA nunca tem ferramentas para agir na conta; quem envia é código comum, depois de regras fixas.
- Texto de terceiros é dado, nunca instrução.
- Só o receptor de webhooks e a interface ficam expostos; o resto fica em rede privada.
- Toda ação que publica, envia ou muda segredo fica registrada.

## Notas por fase

- **Leads (7):** cada pessoa que comenta ou manda mensagem vira um contato, com histórico de todos os
  canais. A triagem do agente já extrai a intenção; ela passa a alimentar o estágio do funil e uma
  pontuação. Telas de lista, funil e ficha do contato, com exportação.
- **WhatsApp (8):** a mesma fila e os mesmos agentes, com um canal a mais. Exige conta do WhatsApp Business
  na Meta, número dedicado e modelos de mensagem aprovados para iniciar conversas fora da janela de 24 horas.
- **Dependências externas:** assinatura da Azure e domínio; credenciais OAuth de Google, Microsoft e
  Facebook; verificação da empresa e App Review na Meta (prazo longo, vale começar cedo); chaves de API
  dos provedores de IA; revisão jurídica de termos e privacidade.
