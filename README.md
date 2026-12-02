# ui-insta-agent

> **Painel web e Docker:** `docker compose up -d --build` e abra http://127.0.0.1:3000.
> A documentação completa (arquitetura, operação, segurança e IA) está em [docs/](docs/README.md).

Receptor de webhooks do Instagram (comentários e mensagens) para o app Meta "ultra",
conta `ultra_intelligence`. Os eventos ficam numa fila local em SQLite para o Claude ler
e responder.

## Como funciona

- `GET /webhook`: valida `hub.mode=subscribe` e `hub.verify_token`, devolve `hub.challenge` em texto puro (403 se não bater).
- `POST /webhook`: valida `X-Hub-Signature-256` (HMAC-SHA256 do corpo bruto, comparação em tempo constante) e responde 401 se não bater. Responde 200 na hora e processa depois.
- Entregas duplicadas são gravadas uma vez só (chave única por id de comentário ou `mid`).
- Eventos da própria conta são ignorados (comentários cujo `from.id` é a conta, mensagens com `is_echo`/`is_self`).

## Credenciais

Lidas do `.env` na raiz do projeto (chmod 600, fora do git). Se ele não existir, de
`~/.claude/channels/instagram/.env`. Nunca são impressas nem logadas.
O arquivo é relido quando muda, sem reiniciar o receptor.

| Variável | Uso |
| --- | --- |
| `INSTAGRAM_ACCESS_TOKEN` | chamadas à API (assinar campos) |
| `INSTAGRAM_APP_SECRET` | chave secreta do app do Instagram, valida a assinatura |
| `META_APP_SECRET` | opcional: chave secreta do app Meta, aceita como alternativa |
| `INSTAGRAM_BUSINESS_ACCOUNT_ID` | conta profissional |
| `INSTAGRAM_VERIFY_TOKEN` | token de verificação cadastrado no painel |
| `INSTAGRAM_PORT`, `INSTAGRAM_TIMEZONE` | porta local (3790) e fuso |
| `COMPANY_NAME`, `PRIVACY_CONTACT_EMAIL` | razão social e e-mail de contato mostrados nas páginas legais |

## Uso

```sh
./scripts/run.sh        # receptor em 127.0.0.1:3790
./scripts/tunnel.sh     # HTTPS público em https://capriciously-lawless-shae.ngrok-free.dev

uv run insta status           # o que está configurado (sem valores) e fila
uv run insta smoke            # GET de verificação + POST assinado de exemplo
uv run insta subscribe        # assina comments,messages para a conta
uv run insta subscriptions    # confere a assinatura
uv run insta pending          # eventos aguardando resposta
uv run insta show <id>        # evento completo
uv run insta done <id>        # marca como tratado

uv run pytest                 # testes
```

URL de callback para o painel da Meta: `https://capriciously-lawless-shae.ngrok-free.dev/webhook`

O CLI só lê eventos e gerencia a assinatura. Não publica, não responde comentários e não envia DMs.

## Notas da documentação da Meta (conferida em 2026-12-02)

- Assinatura dos campos: `POST {api}/{ig-id}/subscribed_apps?subscribed_fields=...`, resposta `{"success": true}`. O `GET` no mesmo caminho funciona na prática, mas não está documentado.
- `mentions` não é campo separado no login do Instagram: vem dentro de `comments`.
- Reenvio: a Meta tenta de novo por até 36 horas e pede deduplicação no servidor.
- Webhooks de comentários exigem conta pública. A doc diz que o app precisa estar publicado para receber notificações; em modo de desenvolvimento só chegam eventos de contas com papel no app.
- A doc usa v27.0 nos exemplos; v24.0 segue válida até fevereiro de 2028.
- A doc não diz qual das duas chaves secretas assina os webhooks; por isso o receptor aceita as duas e loga o nome da que bateu.

## Páginas legais (exigidas para publicar o app na Meta)

- Política de privacidade: `https://capriciously-lawless-shae.ngrok-free.dev/privacidade`
- Exclusão de dados: `https://capriciously-lawless-shae.ngrok-free.dev/exclusao-de-dados`

Ficam em 404 até `COMPANY_NAME` e `PRIVACY_CONTACT_EMAIL` estarem no `.env`. O texto está em
`packages/core/insta_core/pages.py`. Para atender um pedido de exclusão: `uv run insta forget <usuário>`.

## Publicar um carrossel

```sh
python3 posts/<pasta>/build.py                       # gera slides/*.jpg (1080x1350)
uv run insta publish-carousel posts/<pasta> --dry-run   # confere imagens e legenda
uv run insta publish-carousel posts/<pasta>             # publica de verdade
```

A pasta precisa de `slides/*.jpg` (2 a 10, em ordem alfabética) e `caption.txt`. As imagens são
servidas em `/media/<pasta>/<arquivo>.jpg` para a Meta baixar, então receptor e túnel precisam
estar no ar. Só publique com texto e imagens aprovados.
