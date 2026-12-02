"""Páginas públicas exigidas pela Meta: política de privacidade e exclusão de dados.

O texto descreve o que ESTE receptor faz de fato. Se o comportamento do app mudar
(novos dados, novos destinos), atualize o texto e a data.
"""

from __future__ import annotations

from html import escape

UPDATED_AT = "2 de dezembro de 2026"
INSTAGRAM_HANDLE = "ultra_intelligence"

_LAYOUT = """<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} | {company}</title>
<style>
  :root {{ color-scheme: light dark; }}
  body {{ font: 16px/1.6 system-ui, -apple-system, "Segoe UI", sans-serif; max-width: 44rem;
         margin: 0 auto; padding: 2rem 1rem 4rem; }}
  h1 {{ font-size: 1.7rem; line-height: 1.25; margin-bottom: .25rem; }}
  h2 {{ font-size: 1.15rem; margin-top: 2rem; }}
  .meta {{ opacity: .7; margin-top: 0; }}
  nav {{ margin-top: 3rem; padding-top: 1rem; border-top: 1px solid rgba(128,128,128,.4); }}
</style>
</head>
<body>
<h1>{title}</h1>
<p class="meta">{company} · Última atualização: {updated}</p>
{body}
<nav><a href="/privacidade">Política de privacidade</a> · <a href="/exclusao-de-dados">Exclusão de dados</a></nav>
</body>
</html>
"""

_PRIVACY = """
<p>Esta política explica como a {company} trata dados pessoais no aplicativo que conecta a conta
do Instagram <strong>@{handle}</strong> às ferramentas internas de atendimento da empresa. Ela vale
para quem comenta em publicações dessa conta ou envia mensagens diretas a ela.</p>

<h2>1. Quais dados recebemos</h2>
<p>Recebemos da Meta, pela API oficial do Instagram, somente o que você mesmo envia ao interagir com
a conta @{handle}:</p>
<ul>
  <li>o texto do comentário ou da mensagem direta, e o tipo de anexo quando houver;</li>
  <li>seu nome de usuário do Instagram e o identificador da sua conta fornecido pela Meta;</li>
  <li>o identificador da publicação comentada e do comentário ou mensagem;</li>
  <li>a data e a hora da interação.</li>
</ul>
<p>Não recebemos sua senha, seus contatos, sua localização nem o conteúdo de outras conversas suas.
Não coletamos dados de quem apenas visualiza o perfil.</p>

<h2>2. Para que usamos</h2>
<p>Usamos esses dados apenas para ler e responder aos comentários e mensagens enviados à conta
@{handle} e para manter o histórico necessário a esse atendimento. Não usamos os dados para
publicidade, não os vendemos e não montamos perfis de usuários.</p>

<h2>3. Uso de inteligência artificial</h2>
<p>Para preparar respostas, o conteúdo dos comentários e mensagens pode ser processado por um
assistente de inteligência artificial (Claude, fornecido pela Anthropic), que atua como operador
a serviço da {company}.</p>

<h2>4. Com quem compartilhamos</h2>
<ul>
  <li><strong>Meta Platforms</strong>, que opera o Instagram e nos entrega as interações;</li>
  <li><strong>Anthropic</strong>, fornecedora do assistente de inteligência artificial citado acima;</li>
  <li><strong>provedores de infraestrutura</strong> usados para receber as notificações da Meta com
      conexão criptografada.</li>
</ul>
<p>Fora isso, só compartilhamos dados quando exigido por lei ou por ordem de autoridade competente.</p>

<h2>5. Onde e por quanto tempo guardamos</h2>
<p>Os dados ficam em equipamentos sob controle da {company}, com acesso restrito. Mantemos os
registros pelo tempo necessário para atender à interação e os excluímos quando você pede, conforme
as <a href="/exclusao-de-dados">instruções de exclusão de dados</a>.</p>

<h2>6. Seus direitos</h2>
<p>Nos termos da Lei Geral de Proteção de Dados (Lei nº 13.709/2018), você pode pedir confirmação
do tratamento, acesso, correção e exclusão dos seus dados, além de informações sobre o
compartilhamento. Você também pode apagar seus comentários e mensagens diretamente no Instagram.</p>

<h2>7. Contato</h2>
<p>Dúvidas e pedidos sobre dados pessoais: <a href="mailto:{email}">{email}</a>.</p>

<h2>8. Alterações</h2>
<p>Podemos atualizar esta política. A data no topo indica a versão em vigor.</p>
"""

_DELETION = """
<p>Você pode pedir a exclusão dos dados que a {company} guarda sobre as suas interações com a conta
do Instagram <strong>@{handle}</strong> (comentários e mensagens diretas, com seu nome de usuário e
identificador).</p>

<h2>Como pedir</h2>
<ol>
  <li>Envie um e-mail para <a href="mailto:{email}?subject=Exclus%C3%A3o%20de%20dados">{email}</a>
      com o assunto <strong>Exclusão de dados</strong>.</li>
  <li>Informe o seu nome de usuário do Instagram (por exemplo, @seunome).</li>
  <li>Para confirmarmos que o pedido é seu, podemos pedir que você envie uma mensagem direta para
      @{handle} a partir da mesma conta.</li>
</ol>

<h2>O que acontece depois</h2>
<p>Confirmada a titularidade, apagamos dos nossos registros todos os comentários e mensagens
associados à sua conta e respondemos ao seu e-mail avisando que a exclusão foi concluída, dentro
do prazo previsto na Lei Geral de Proteção de Dados.</p>

<h2>O que não depende de nós</h2>
<p>Os comentários e mensagens continuam existindo no próprio Instagram até você apagá-los por lá.
Para remover o conteúdo do Instagram, apague o comentário na publicação ou a mensagem na conversa.
Dados mantidos pela Meta seguem a política de privacidade dela.</p>

<p>Veja também a nossa <a href="/privacidade">política de privacidade</a>.</p>
"""


def _render(title: str, body: str, company: str, email: str) -> str:
    values = {"company": escape(company), "email": escape(email), "handle": INSTAGRAM_HANDLE}
    return _LAYOUT.format(title=title, updated=UPDATED_AT, body=body.format(**values), **values)


def privacy_page(company: str, email: str) -> str:
    return _render("Política de privacidade", _PRIVACY, company, email)


def deletion_page(company: str, email: str) -> str:
    return _render("Exclusão de dados", _DELETION, company, email)
