# Roteiro de testes manuais

Fluxos de tela que não são cobertos pelos testes automáticos. Marque cada item ao testar.

## Fase 8B — Tela de pedidos

Pré-requisito: ter pelo menos 2 tamanhos, 3 pizzas (uma marcada como "não aceita meio a meio"),
1 borda e 1 bebida cadastrados em **Produtos**.

**Novo pedido de balcão**
- [ ] Pedidos → **Novo pedido** abre a janela com a aba Pizza selecionada
- [ ] Trocar o tamanho atualiza os preços dos sabores; sabores não vendidos no tamanho ficam desabilitados
- [ ] Marcar mais sabores que o tamanho permite mostra a mensagem de limite e não marca
- [ ] Combinar a pizza "só inteira" com outro sabor mostra a mensagem em vermelho no lugar do valor
- [ ] Marcar borda/adicional soma ao valor da pizza
- [ ] **Adicionar pizza** coloca o item na lista da direita e limpa a escolha
- [ ] Aba **Bebidas e outros**: escolher produto, quantidade 2 e **Adicionar produto**
- [ ] O botão ✕ remove o item e o total é recalculado
- [ ] **Salvar pedido** fecha a janela, o pedido aparece no topo da lista como "Recebido" e fica selecionado

**Pedido de entrega**
- [ ] Escolher **Entrega** mostra endereço e taxa; total soma a taxa
- [ ] Salvar sem nome/telefone/endereço mostra a mensagem e a janela continua aberta
- [ ] Desconto maior que o subtotal mostra erro nos totais

**Andamento e cancelamento**
- [ ] O botão laranja leva o pedido por Em preparação → Pronto → Entregue; depois fica desabilitado
- [ ] **Editar** só fica habilitado em pedidos "Recebido"; a edição abre com os itens e dados do pedido
- [ ] **Cancelar pedido** pede o motivo; sem motivo não cancela; o pedido fica cinza e o detalhe mostra o motivo
- [ ] Pedido entregue não pode ser cancelado

**Lista**
- [ ] Filtros de status mostram só os pedidos daquele status
- [ ] ‹ e › mudam o dia; **Hoje** volta para o dia atual
- [ ] O rodapé mostra quantidade e soma dos pedidos do dia, sem os cancelados
- [ ] Fechar e abrir o programa mantém os pedidos
