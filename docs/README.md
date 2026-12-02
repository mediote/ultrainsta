# Documentação do ui-insta-agent

Painel local para operar a conta do Instagram `@ultra_intelligence`: recebe comentários e mensagens
por webhook, deixa você responder e publicar com confirmação, e gera rascunhos com IA.

| Documento | Para quê |
| --- | --- |
| [Arquitetura (diagrama)](arquitetura.html) | Visão dos componentes e das fronteiras de rede. Abra no navegador. |
| [Arquitetura (texto)](arquitetura.md) | Os mesmos componentes, com o papel de cada um e os fluxos principais. |
| [Operação](operacao.md) | Subir, parar, atualizar, comandos do dia a dia e solução de problemas. |
| [Segurança](seguranca.md) | O que fica exposto, o que protege o painel e onde ficam as credenciais. |
| [IA no painel](ia.md) | Como os rascunhos são gerados, credenciais aceitas, modelos e skills. |

## Em uma página

- **Só o receptor é público.** A Meta entrega webhooks pelo túnel ngrok ao receptor (`:3790`). Ele valida a
  assinatura, responde 200 e grava o evento no PostgreSQL.
- **O painel é local.** Você abre `http://127.0.0.1:3000`. O Next.js repassa `/api/*` para a API do painel
  (`:3791`), que não tem porta publicada.
- **Nada sai sem confirmação.** Responder e publicar exigem um passo explícito na tela. A IA só devolve
  texto para o campo de edição.
- **Tudo roda com `docker compose up -d`.** Cinco serviços: `db`, `receiver`, `admin`, `web`, `tunnel`.
