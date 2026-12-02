# Segurança

O painel publica posts e envia mensagens pela conta. Ele exige login, separa os dados por organização e,
nesta fase, continua acessível só desta máquina. O detalhe do isolamento está em
[organizacoes.md](organizacoes.md).

## O que cada rede alcança

| Origem | Alcança | Não alcança |
| --- | --- | --- |
| Internet (pelo túnel) | `receiver`: `/webhook`, `/health`, `/privacidade`, `/exclusao-de-dados`, `/media/<post>/<slide>.jpg` | Painel, API do painel, banco |
| Esta máquina (`127.0.0.1`) | `web` em `:3000` e `receiver` em `:3790` | API do painel e banco, que não têm porta publicada |
| Rede do Compose | Todos os serviços entre si | – |

## Proteções

- **Assinatura dos webhooks.** Todo `POST /webhook` precisa de `X-Hub-Signature-256` válido, comparado em
  tempo constante. Sem chave secreta configurada, tudo é recusado.
- **Rotas separadas.** O app público não tem nenhuma rota `/api`. Há um teste que garante isso
  (`test_public_receiver_has_no_admin_routes`).
- **Host e origem.** O `apps/web/proxy.ts` recusa pedidos cujo `Host` não seja `localhost`/`127.0.0.1` (bloqueia
  DNS rebinding) e ações `POST`/`PUT` vindas de outra origem (bloqueia CSRF). A API do painel repete a
  checagem de `Host`.
- **Confirmação explícita.** Responder mostra o destino antes de enviar; publicar exige digitar o nome do
  post. No servidor, publicar exige o nome no corpo e recusa posts já publicados.
- **Nomes de arquivo.** Só `posts/<nome>/slides/<arquivo>.jpg` é servido, com nomes validados por expressão
  regular. HTML, legenda e caminhos com `..` dão 404.
- **IA sem ferramentas.** Ver [ia.md](ia.md).

## Credenciais

- Ficam no `.env` (permissão 600), fora do git (`.gitignore`) e fora das imagens (`.dockerignore`).
- O token do Instagram vai só no cabeçalho `Authorization`; nunca em URL, log ou mensagem de erro.
- O log de acesso do uvicorn fica desligado, porque a URL de verificação carrega o verify token.
- O authtoken do ngrok não é copiado: o contêiner monta o `ngrok.yml` do host, somente leitura.

## Dados pessoais

A fila guarda texto de comentários e mensagens, nome de usuário e identificador de quem escreveu. Para
atender um pedido de exclusão: `insta forget <usuário>`. O compromisso público está nas páginas
`/privacidade` e `/exclusao-de-dados` (texto em `packages/core/insta_core/pages.py`).

## Limites conhecidos

- **Exposição:** o login protege o painel, mas ele ainda roda em HTTP local. Antes de expor a porta 3000,
  ponha HTTPS na frente e `INSTA_COOKIE_SECURE=1`.
- **Túnel gratuito.** Quem abre as páginas legais num navegador vê primeiro um aviso do ngrok.
- **Dependência desta máquina.** Com o computador desligado, nada é recebido; a Meta reenvia por até 36 horas.
