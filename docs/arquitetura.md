# Arquitetura

O diagrama interativo está em [arquitetura.html](arquitetura.html). Este texto descreve os mesmos
componentes.

## Componentes

| Serviço | Tecnologia | Porta | Exposição | Papel |
| --- | --- | --- | --- | --- |
| `tunnel` | ngrok | – | Internet (HTTPS, domínio fixo) | Leva as chamadas da Meta até o receptor. |
| `receiver` | FastAPI (`insta_agent.main`) | 3790 | Internet, pelo túnel; `127.0.0.1` no host | Webhook, páginas legais e imagens dos posts. |
| `db` | PostgreSQL 17 | 5432 | Só a rede do Compose | Fila de eventos, respostas enviadas e nomes de usuário. |
| `admin` | FastAPI (`insta_agent.admin`) | 3791 | Só a rede do Compose | API do painel: lê a fila, responde, publica, gera rascunhos. |
| `web` | Next.js 16 | 3000 | `127.0.0.1` no host | Interface. Repassa `/api/*` para `admin`. |

Fora do Compose: a Meta (webhooks e API do Instagram), a Anthropic (rascunhos), e duas pastas do host
montadas nos contêineres: `posts/` (slides e legendas) e `~/.claude/skills` (somente leitura).

## Fluxos

### Chega um comentário ou uma mensagem

1. A Meta faz `POST /webhook` na URL pública do túnel.
2. O receptor confere o `X-Hub-Signature-256` (HMAC-SHA256 do corpo com a chave secreta do app) e responde
   200 na hora. Sem assinatura válida, 401.
3. Depois da resposta, o evento é normalizado e gravado. A chave única `event_key` descarta reenvios.
   Eventos da própria conta (ecos de DM, comentários próprios) são ignorados.
4. O painel consulta a fila a cada 10 segundos e mostra o evento em "Caixa de entrada".

### Você responde

1. No painel, você escreve ou pede um rascunho à IA, e clica em "Enviar resposta".
2. O painel mostra o destino e pede "Confirmar envio".
3. A API do painel chama a API do Instagram (`/{comentário}/replies` ou `/{conta}/messages`), grava a
   resposta e marca o evento como tratado. Um evento respondido não aceita segunda resposta.

### Você publica um carrossel

1. O `build.py` do post gera `posts/<nome>/slides/*.jpg`; a legenda fica em `caption.txt`.
2. No painel você revisa os slides, edita a legenda e digita o nome do post para confirmar.
3. A API do painel confere se cada imagem está acessível em `/media/...` pelo túnel, cria os contêineres de
   mídia na Meta, publica e grava `published.json`. Um post com esse arquivo não é publicado de novo.

## Código

| Módulo | Conteúdo |
| --- | --- |
| `insta_agent/main.py` | App público: webhook, `/privacidade`, `/exclusao-de-dados`, `/media`. |
| `insta_agent/admin.py` | App do painel: todas as rotas `/api/*`. |
| `insta_agent/graph.py` | Cliente da API do Instagram. O token vai só no cabeçalho. |
| `insta_agent/store.py` | Fila. PostgreSQL com `DATABASE_URL`; SQLite sem ela (testes e uso sem Docker). |
| `insta_agent/events.py` | Normaliza os payloads de webhook (os dois formatos documentados pela Meta). |
| `insta_agent/posts.py` | Pastas de posts e validação de nomes de arquivo. |
| `insta_agent/ai.py` | Rascunhos e geração de posts com o Claude Agent SDK, sem ferramentas. |
| `insta_agent/slides.py` | Formato do texto de um carrossel e geração das imagens (Chromium headless). |
| `insta_agent/cli.py` | Comando `insta` (status, fila, assinatura, publicação, migração). |
| `web/` | Painel Next.js: `app/` (páginas), `components/`, `lib/api.ts`, `proxy.ts`. |
