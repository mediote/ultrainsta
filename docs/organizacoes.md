# Organizações, login e administração

A plataforma é multi-organização: cada organização tem os próprios membros, contas do Instagram, agentes,
posts, chaves de IA e histórico. Uma organização nunca enxerga dados de outra.

## Primeiro acesso

1. `docker compose up -d --build`
2. Abra http://127.0.0.1:3000 e clique em **Criar conta**.
3. **A primeira pessoa a se cadastrar assume a organização inicial**, que já contém a conta do Instagram do
   `.env` e todos os dados existentes, e vira administradora da plataforma.
4. Quem se cadastra depois cria uma organização nova e vazia. Para fechar o cadastro e trabalhar só por
   convite, ponha `INSTA_SIGNUP_OPEN=0` no `.env` e recrie o serviço `admin`.

O login é local (e-mail e senha guardados no banco, sessão em cookie). Login com Google, Microsoft e Meta
entra quando a plataforma tiver URL pública fixa.

## Papéis

| Papel | Pode |
| --- | --- |
| Leitor | Consultar caixa de entrada, posts, agentes e atividade. |
| Editor | O anterior, e responder, publicar, gerar posts e gerenciar agentes. |
| Administrador | O anterior, e acessar Administração: contas, chaves, membros, auditoria. |
| Dono | O anterior, e nomear ou remover outros donos. Toda organização mantém pelo menos um. |

## Administração

Em **Administração** (administradores e donos):

- **Organização:** nome exibido na navegação.
- **Contas do Instagram:** conectar por token (conferido na Meta e guardado cifrado) e desconectar. Por
  enquanto a plataforma opera a primeira conta conectada; o seletor de contas e a conexão por login do
  Instagram vêm na Fase 2.
- **Inteligência artificial:** chave de API da Anthropic ou token de assinatura Claude da organização. É a
  credencial usada pelos rascunhos, pela geração de posts e pelos agentes daquela organização.
- **Membros:** incluir com papel e senha provisória, remover.
- **Auditoria:** quem respondeu, publicou, mudou agente, membro, conta ou segredo, e quando.

Segredos são somente escrita: depois de salvos, a interface mostra só os quatro últimos caracteres.

## Limites desta fase

- **Convites:** só é possível incluir quem ainda não tem conta na plataforma. Quem já tem conta em outra
  organização precisa de um convite com aceite, que ainda não existe.
- **Senha provisória:** quem é incluído por um administrador deve trocá-la em "Sua conta" (clique no próprio
  nome, na navegação). A troca ainda não é obrigatória no primeiro acesso.
- **Cadastro aberto:** `INSTA_SIGNUP_OPEN=1` é adequado só enquanto o painel roda nesta máquina. Antes de
  expor na internet, feche o cadastro: organizações sem chave própria usam a IA padrão da plataforma, e o
  primeiro cadastro de uma instalação assume a organização inicial.
- **Limite de tentativas de login:** é por e-mail (5 erros em 15 minutos). Limite por endereço de rede entra
  junto com o proxy de produção.

## Como o isolamento é garantido

1. **Sessão:** toda rota de `/api` exige login e roda no escopo da organização da sessão.
2. **Consultas:** todo acesso a dados de domínio filtra pela organização ativa; sem organização ativa o
   código falha em vez de consultar tudo.
3. **Banco:** no PostgreSQL, as tabelas de domínio têm Row-Level Security, e as conexões da aplicação
   rodam com um papel sem privilégios (`insta_app`). Mesmo uma consulta sem filtro só vê a organização ativa.
4. **Arquivos:** os posts ficam em `posts/<id da organização>/`.
5. **Webhooks:** cada entrega é atribuída à organização que conectou a conta; entregas de contas
   desconhecidas são descartadas.

Para conferir no banco real: `docker compose run --rm admin insta check-isolation`.

## A chave de cifra

`INSTA_SECRET_KEY` (no `.env`) cifra tokens do Instagram e chaves de IA no banco. **Guarde uma cópia:** sem
ela, os segredos salvos não podem ser lidos e precisam ser cadastrados de novo.
