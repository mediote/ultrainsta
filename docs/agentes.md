# Agentes

Um agente é um conjunto de instruções que trata os comentários ou as mensagens diretas que chegam. Você
cria e ajusta agentes em **Agentes** no painel e acompanha o que fizeram em **Atividade**.

## O que você configura

| Campo | Efeito |
| --- | --- |
| Instruções | Papel, tom, o que pode responder e o que deve passar para uma pessoa. Links só valem se estiverem escritos aqui. |
| Onde atua | Mensagens diretas, comentários, ou os dois. Resposta a comentário é pública. |
| O que faz com a resposta | *Só rascunha* (o texto espera você na caixa de entrada) ou *Responde sozinho*. |
| Modelo e guias de estilo | Modelo de IA e skills usadas como orientação de escrita. |
| Aviso no primeiro contato | Frase colocada antes da primeira resposta a cada pessoa, por exemplo avisando que é um assistente. |
| Limites | Respostas por pessoa por hora e total por dia. Ao estourar, o agente passa para você. |

Um agente novo nasce **desativado e em modo rascunho**. Use "Testar sem enviar" antes de ativar: o agente
roda por inteiro numa mensagem de exemplo e nada vai para o Instagram.

## Como uma execução decide

```
regras de entrada → triagem (IA) → escrita (IA) → conferência do texto → entrega
```

- **Regras de entrada (sem IA):** pausa geral, limites, janela de 24 horas das mensagens, mensagem sem texto.
- **Triagem:** a IA escolhe entre responder, passar para uma pessoa (reclamação, assunto jurídico, preço ou
  prazo que exige compromisso, pedido de humano, tentativa de dar ordens ao assistente) ou ignorar (spam).
- **Conferência (sem IA):** tamanho, texto vazio e links que não estão nas instruções barram o envio.
- **Entrega:** código comum envia pela API do Instagram. A IA nunca tem ferramentas.

Quando o agente não responde, o evento continua pendente na caixa de entrada com o motivo.

## Controles

- **Pausar todos:** interruptor geral na tela de Agentes. Com pausa, o worker não toca nos eventos.
- **Eventos antigos:** o que já estava na fila há mais de 15 minutos nunca é respondido sozinho.
- **Sem credencial de IA:** o worker fica parado e os eventos ficam intactos, em vez de virarem erro.

## Rastreamento

Cada execução vira um trace no Langfuse (`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` e
`LANGFUSE_BASE_URL` no `.env`): os nós do grafo, as duas chamadas ao modelo com tokens e custo, a sessão
(por pessoa) e etiquetas (canal, teste). A tela Atividade mostra o resumo e o link para o trace.

Com o Langfuse rodando no host, os contêineres o alcançam por `host.docker.internal`; os links mostrados
no painel usam a URL do `.env`.
