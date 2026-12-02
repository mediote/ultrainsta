# Operação

## Subir e parar

```sh
docker compose up -d --build     # sobe tudo (reconstrói se o código mudou)
docker compose ps                # estado dos serviços
docker compose logs -f receiver  # acompanha os webhooks chegando
docker compose down              # para tudo; os dados ficam no volume pgdata
```

Painel: http://127.0.0.1:3000

O `.env` na raiz do projeto fornece as credenciais aos contêineres. Depois de mudar o `.env`, recrie os
serviços que o usam: `docker compose up -d receiver admin`.

## Variáveis do `.env`

| Variável | Uso |
| --- | --- |
| `INSTAGRAM_ACCESS_TOKEN` | Chamadas à API do Instagram. Expira no fim de janeiro de 2027. |
| `INSTAGRAM_APP_ID` | ID do app do Instagram, para o login do Instagram. |
| `INSTAGRAM_APP_SECRET` | Valida a assinatura dos webhooks e troca o código do login. |
| `INSTAGRAM_VERIFY_TOKEN` | Token de verificação cadastrado no painel da Meta. |
| `INSTAGRAM_BUSINESS_ACCOUNT_ID` | Conta profissional. |
| `COMPANY_NAME`, `PRIVACY_CONTACT_EMAIL` | Mostrados nas páginas legais. |
| `POSTGRES_PASSWORD` | Senha do banco do Compose. |
| `INSTA_SECRET_KEY` | Cifra dos segredos no banco. Guarde uma cópia. |
| `INSTA_SIGNUP_OPEN` | `1` permite cadastro aberto; `0` só por convite. |
| `ANTHROPIC_API_KEY` ou `CLAUDE_CODE_OAUTH_TOKEN` | Credencial da IA dentro do Docker. Ver [ia.md](ia.md). |
| `INSTA_AI_MODEL` | Modelo padrão dos rascunhos (opcional). |
| `NGROK_DOMAIN` | Domínio do túnel, se mudar (opcional). |

## Comandos úteis

O CLI roda dentro da imagem:

```sh
docker compose run --rm admin insta status
docker compose run --rm admin insta pending
docker compose run --rm admin insta smoke --base https://capriciously-lawless-shae.ngrok-free.dev
docker compose run --rm admin insta subscriptions
docker compose run --rm admin insta forget <usuário>     # pedido de exclusão de dados
```

Banco:

```sh
docker compose exec db psql -U insta -d insta -c "select id, kind, status, username from events order by id desc limit 20"
docker compose exec db pg_dump -U insta insta > backup.sql
```

## Novo post

No painel: **Posts → Novo post**. Descreva o tema, escolha quantos pontos, o modelo e as skills, e clique
em "Gerar rascunho". Em cerca de 15 a 60 segundos o painel abre o rascunho com:

- os slides já renderizados (1080×1350);
- a lista "Confira antes de publicar", com o que a própria IA marcou como passível de erro;
- o texto de cada slide em campos editáveis ("Salvar e gerar imagens de novo" refaz as imagens);
- a legenda, com sugestão por IA, e o botão de publicar, que exige digitar o nome do post.

Um rascunho fica em `posts/<data>-<tema>/` (`post.json`, `caption.txt`, `slides/`) e pode ser apagado pelo
painel. Posts publicados não podem ser editados nem apagados por ali.

O post de 2026-12-02 foi feito antes dessa função, com um `build.py` próprio; por isso não tem texto
editável no painel.

## Sem Docker

Os scripts continuam funcionando, cada um em um terminal, com a fila em SQLite (`data/events.db`):
`./scripts/run.sh`, `./scripts/tunnel.sh`, `./scripts/admin.sh`, `./scripts/web.sh`.
Não rode os dois modos ao mesmo tempo: usam as mesmas portas e o mesmo domínio do túnel.

## Testes

```sh
uv run pytest                              # backend (100 testes, sem rede)
cd apps/web && npm run typecheck && npm run lint
```

## Problemas comuns

| Sintoma | Causa provável | O que fazer |
| --- | --- | --- |
| "Túnel público: Atenção" no Status | ngrok caiu ou o domínio está em uso por outro processo | `docker compose restart tunnel`; confira se não há `ngrok` rodando no host |
| Nenhum evento chega | App Meta em modo de desenvolvimento só entrega eventos de contas com papel no app | Teste com uma conta com papel; confira `insta subscriptions` |
| Publicação falha com "imagem inacessível" | Receptor ou túnel fora do ar | Confira o Status; a Meta precisa baixar as imagens pela URL pública |
| "Meta recusou ... 24 horas" ao responder DM | A janela de resposta fechou | Só dá para responder até 24 h depois da última mensagem da pessoa |
| "Conta Claude para rascunhos: Atenção" | Sem credencial de IA no contêiner | Ver [ia.md](ia.md) |
| Token do Instagram inválido | Expirou ou foi revogado | Gere outro no painel da Meta e atualize o `.env` |
