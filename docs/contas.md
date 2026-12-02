# Contas do Instagram

Uma organização pode operar várias contas profissionais do Instagram. Cada conta tem a própria caixa de
entrada, os próprios agentes, posts e histórico de execuções. A chave de IA, os membros e a pausa geral dos
agentes são da organização.

## Trocar de conta

Com mais de uma conta conectada, o menu lateral mostra o seletor **Conta do Instagram**. A escolha vale
para a sua sessão; cada pessoa da equipe pode estar em uma conta diferente.

## Conectar pelo login do Instagram

Em **Administração → Contas do Instagram → Conectar com o Instagram**. Você é levado ao Instagram,
autoriza o app e volta ao painel com a conta conectada. O acesso vale 60 dias e é renovado
automaticamente pelo worker quando faltam menos de 15.

Pré-requisitos, uma vez por instalação:

1. `INSTAGRAM_APP_ID` e `INSTAGRAM_APP_SECRET` no `.env` (ID e chave secreta do app do Instagram).
2. No painel da Meta: **Instagram → Configuração da API com login do Instagram → 3. Configurar o login
   da empresa no Instagram → Configurações de login da empresa → URIs de redirecionamento do OAuth**,
   cadastre exatamente:

   `https://<seu domínio público>/oauth/instagram/callback`

   Nesta máquina: `https://capriciously-lawless-shae.ngrok-free.dev/oauth/instagram/callback`.
   O painel pode acrescentar uma barra no final; se a Meta recusar o retorno, confira se os dois lados
   estão idênticos.
3. `INSTA_PANEL_URL` apontando para o endereço em que você abre o painel (padrão `http://127.0.0.1:3000`).

Com o app em modo de desenvolvimento, só contas com papel no app conseguem autorizar. Conectar contas de
terceiros exige app publicado, verificação da empresa e App Review com acesso avançado.

## Conectar por token

**Conectar por token** aceita um token gerado no painel do app. É útil para a primeira conta ou quando o
login ainda não está configurado. O sistema não sabe quando um token colado vence; o worker tenta renová-lo
na primeira oportunidade para descobrir, e a partir daí renova como os demais. A Meta só aceita renovar
tokens com mais de 24 horas, então um token recém-colado é renovado no dia seguinte.

## O que acontece ao conectar

1. O token é conferido na Meta e guardado cifrado (`INSTA_SECRET_KEY`).
2. A conta é identificada pelo `user_id` de `/me`, que é o id que chega nos webhooks.
3. Os webhooks da conta são assinados (`comments` e `messages`). Se a Meta recusar, a conta fica
   conectada e o painel avisa que os eventos não vão chegar.
4. Uma conta só pode estar conectada a uma organização.

## Como o login é protegido

- O `state` enviado ao Instagram é assinado, vale 10 minutos, serve uma única vez e fica preso à pessoa e
  à organização que iniciaram a conexão.
- O retorno da Meta chega ao receptor público, que **não** troca o código: só repassa `code` e `state` ao
  painel. A troca acontece na API, com a sessão de quem está logado, que confere se o `state` é dela.
- A chave secreta do app e os tokens nunca passam pelo navegador.

## Onde ficam os arquivos

`posts/<organização>/<conta>/<post>/`. As imagens são servidas publicamente em
`/media/<organização>/<conta>/<post>/<arquivo>.jpg` para a Meta baixar ao publicar.

## Desconectar

Apaga o token e tira a conta de uso; webhooks dela passam a ser descartados. Os eventos, agentes, execuções
e posts daquela conta ficam guardados e **voltam se a mesma organização reconectar a conta**. Se outra
organização conectar essa conta depois, ela começa do zero, sem herdar nada.
