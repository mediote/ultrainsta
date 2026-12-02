# Painel de métricas

A tela **Painel** mostra, para a conta do Instagram em uso, o período escolhido (7, 30 ou 90 dias) comparado
com o período anterior de mesmo tamanho.

## O que aparece

| Bloco | De onde vem |
| --- | --- |
| Seguidores | Um registro por dia feito pela plataforma (`followers_count` da conta). |
| Contas alcançadas | Série diária `reach` dos insights da conta. |
| Visualizações | Total do dia (`views`) dos insights da conta, registrado a cada coleta. |
| Recebidos e respondidos | Eventos da caixa de entrada, pelo dia em que chegaram e pelo dia em que foram respondidos. |
| Tempo mediano de resposta | Entre a chegada e a resposta, só dos eventos respondidos no período. |
| O que os agentes fizeram | Execuções reais dos agentes por desfecho. Testes de agente não entram. |
| Custo de IA | Soma do custo registrado em cada execução real. |
| Por agente | Execuções, respostas, repasses, erros, tempo médio e custo de cada agente. |

## Coleta

O worker coleta as métricas de cada conta ao subir e a cada 6 horas, e grava na tabela `account_daily`
(uma linha por conta e por dia; o dia corrente vai sendo atualizado).

- **Seguidores não têm histórico na Meta.** A série começa no primeiro dia em que a plataforma coletou.
- **O alcance tem histórico.** A primeira coleta já traz cerca de 20 dias; a Meta fecha cada dia na manhã
  seguinte, então o dia corrente só aparece no dia seguinte.
- **Dia sem coleta fica vazio, não zero.** Se o worker ficou parado, o gráfico mostra a falha na série.
- **Uma métrica recusada não derruba as outras.** Cada chamada à Meta é independente.
- Os dias seguem o fuso de `INSTAGRAM_TIMEZONE`. O alcance segue o dia da Meta, que fecha às 8h UTC.

## Limites conhecidos

- A comparação com o período anterior só existe quando há dados nele; no começo aparece "sem base".
- Métricas por post continuam na tela **Publicados**; o painel não guarda histórico por post.
- Os números são por conta. Para ver outra conta, troque no seletor do menu.
