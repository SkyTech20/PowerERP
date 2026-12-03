# PowerERP: comparativo com o SCOR e as normas ISO

Versão 2, 03/12/2026. Baseado no código do repositório SkyTech20/PowerERP até o PR #83.
Versão 1 (25/11/2026) considerava o código até o PR #47.
Versão em inglês para o Mohamed: `PowerERP-SCOR-ISO-Gap-Analysis-EN.md`.

Legenda: ✅ atende · 🟡 atende em parte · ❌ falta · ⏳ planejado

---

## 1. Resumo

- **SCOR não é uma certificação.** É o modelo de referência da ASCM (antiga APICS) que divide a cadeia de suprimentos em processos padrão e define métricas para cada um. Um ERP "segue o SCOR" quando cobre esses processos e consegue calcular as métricas. Não existe selo.
- **Nenhuma ISO certifica um ERP.** As ISOs certificam a **empresa** (ISO 9001, ISO 27001, ISO 22000). Um software pode ser **avaliado** pela ISO/IEC 25010 (qualidade de software) e pode **dar suporte** para o cliente se certificar. A frase correta para o Mohamed é: "o PowerERP é desenvolvido alinhado ao SCOR e à ISO/IEC 25010 e dá suporte aos requisitos da ISO 9001, ISO 22000/HACCP, da SFCR e da Lei 25 do Quebec".
- **O que mudou desde a versão 1** (PRs #54 a #62, de 25 e 26/11; e #76 a #83, de 30/11 a 03/12): os passos 1 a 7 e o 9 do plano estão prontos. A recepção dá entrada no estoque com o lote do fornecedor. Há ordens de produção com consumo por lote, genealogia e custo real. O chão de fábrica grava os passos da receita, os desvios e as ações corretivas. Foram feitos o rastreio e recall de um lote, a trilha de auditoria com bloqueio de login, o status do lote com não conformidades, o painel de indicadores SCOR e o pacote da Lei 25. Na compra, a fatura de fornecedor agora puxa o PO e a recepção, com 3-way match e variação de preço.
- **O que ainda falta:** pedido de venda com expedição (e as métricas de pedido perfeito que dependem dele), alergênicos, avaliação de fornecedores, reforço de segurança (MFA, backup criptografado fora do servidor, teste de restauração, varredura de dependências), MRP, RMA, calibração e CAPA.

| Referência | Versão 1 (PR #47) | Hoje (PR #83) | Depois dos passos 8, 10, 11 e 12 |
|---|---|---|---|
| SCOR (processos) | 🟡 cerca de 45% | 🟡 cerca de 70% | ✅ cerca de 85% |
| SCOR (métricas) | ❌ | 🟡 custo, ativos e parte da confiabilidade | ✅ |
| ISO/IEC 25010 | 🟡 boa base | 🟡 / ✅ | ✅ |
| ISO/IEC 27001 (suporte) | 🟡 | 🟡 / ✅ | ✅ |
| ISO 9001 (suporte) | 🟡 | 🟡 / ✅ | ✅ |
| ISO 22000 / HACCP / SFCR | 🟡 base pronta, falta execução | ✅ falta só alergênicos | ✅ |
| Lei 25 do Quebec | ❌ / 🟡 | ✅ | ✅ |

As porcentagens são uma estimativa da cobertura, não uma medida oficial.

---

## 2. SCOR (Supply Chain Operations Reference)

O SCOR clássico (versão 12) tem 6 processos: **Plan, Source, Make, Deliver, Return, Enable**. A versão atual, **SCOR Digital Standard (SCOR DS)**, renomeou e reorganizou em 7: **Orchestrate, Plan, Order, Source, Transform, Fulfill, Return**. A tabela usa os nomes clássicos, com o nome novo entre parênteses.

### 2.1 Processos

| Processo | O que o PowerERP já tem | O que falta | Situação |
|---|---|---|---|
| **Plan** (Plan) | Reposição por ponto de pedido / máximo, que gera pedidos de compra por fornecedor; calendários de trabalho; capacidade de centros de trabalho e recursos; matriz de setup; disponibilidade e falta de cada material na ordem de produção | Previsão de demanda, plano mestre (MPS), MRP (explosão das necessidades pelas receitas), S&OP, plano de capacidade (CRP), sequenciamento | 🟡 |
| **Source** (Source) | Fornecedores e itens do fornecedor; pedidos de compra; recepção que **dá entrada no estoque** com lote, lote do fornecedor, validade e location (PR #54); fatura de fornecedor puxada do PO e da recepção, com 3-way match, impostos por grupo do produto e ajuste do custo do estoque pela variação de preço (PRs #76 a #80); conta contábil, centro de custo e projeto vindos do produto; integração SkyAI | Inspeção de recebimento, avaliação de fornecedor (entrega no prazo, qualidade), fornecedor aprovado por item | 🟡 / ✅ |
| **Make** (Transform) | Cadastros completos de produção; **ordens de produção** (M3a, PR #55) a partir da receita aprovada; chão de fábrica (M3b, PR #56): saída dos materiais por lote em FEFO, backflush, report do lote produzido, devolução, genealogia e custo real com variação; **passos da receita gravados** no chão de fábrica (M4, PR #60) com limites, desvio, ação corretiva, segunda assinatura e papel exigido; coprodutos e subprodutos; tela guiada do chão de fábrica (PR #83) | Sequenciamento, OEE, refugo por motivo, apontamento de tempo por operação | ✅ |
| **Deliver** (Order + Fulfill) | Clientes com endereços de entrega, tabelas de preço e descontos, fatura com impostos pelo local de entrega, baixa do estoque ao postar (FEFO / FIFO / LIFO; lote vencido ou não liberado nunca é vendido), impressão FR/EN | **Pedido de venda** com data prometida, reserva / ATP (disponível para prometer), separação e expedição (packing slip, bill of lading), contas a receber | 🟡 |
| **Return** (Return) | Nota de crédito com devolução ao estoque no mesmo lote / localização / série, ao custo original; status do lote (liberado, retido, quarentena, rejeitado) e não conformidades (PR #59) | Autorização de devolução (RMA), motivo da devolução, devolução ao fornecedor | 🟡 |
| **Enable** (Orchestrate) | Cadastros mestres, impostos com histórico de alíquotas, controle de acesso por perfil com histórico, **trilha de auditoria e log de segurança** (PR #58), **painel de indicadores** (PR #61), backups automáticos, ajuda no ERP FR/EN, cenários de demonstração | Regras de negócio configuráveis por cliente, gestão de riscos da cadeia | ✅ |

### 2.2 Métricas de nível 1 do SCOR

O SCOR mede 5 atributos de desempenho (o SCOR DS acrescentou sustentabilidade e resiliência). Desde o PR #61, **Reports > Supply chain indicators** mostra os números de um período agrupados por esses atributos.

| Atributo | Métrica principal | O que o painel já mostra | O que falta |
|---|---|---|---|
| Confiabilidade | Perfect Order Fulfillment (pedido perfeito: completo, no prazo, sem erro) | Notas de crédito, não conformidades por origem e gravidade, desvios do chão de fábrica | Pedido de venda com data prometida e data de entrega real |
| Responsividade | Order Fulfillment Cycle Time (tempo do pedido à entrega) | Datas das faturas, recepções e ordens de produção | Data do pedido de venda e da expedição |
| Agilidade | Upside / downside flexibility | Capacidade de centros e recursos | Plano de produção (MPS) |
| Custo | Custo total da cadeia, custo dos produtos vendidos (COGS) | Custo dos movimentos de saída, custo real das ordens de produção com a variação, variação de preço de compra | Contabilização no razão |
| Ativos | Cash-to-cash cycle time, giro de estoque, dias de estoque | Dias de cobertura por produto, itens parados, lotes a vencer e retidos | Contas a receber para o cash-to-cash |

---

## 3. ISO/IEC 25010:2023 (qualidade do produto de software)

É a norma que avalia o **próprio software**. A versão 2023 tem 9 características.

| Característica | O que o PowerERP já tem | O que falta | Situação |
|---|---|---|---|
| Adequação funcional | Os módulos validam as regras (estoque negativo, lote / validade obrigatórios, preço mínimo, numeração sem buracos, lote não liberado não sai, passo crítico bloqueia o report) | Pedidos de venda, contas a receber, MRP | 🟡 |
| Eficiência de desempenho | PostgreSQL, uma transação por requisição, paginação, ordem de bloqueio documentada | Não há teste de carga nem meta de tempo de resposta | 🟡 |
| Compatibilidade | API REST, web services no formato PowerWARE para o SkyAI, exportação .xlsx (rastreio, auditoria, dados pessoais), Docker, várias instâncias no mesmo banco | Importação / exportação CSV padrão, EDI | 🟡 |
| Capacidade de interação (antiga usabilidade) | Telas padronizadas, FR/EN, ajuda F1 por tela e por campo, erros no campo, telas sem acesso escondidas, chão de fábrica guiado em passos com confirmação antes de tirar do estoque (PR #83) | Teste com usuários reais, acessibilidade (WCAG) verificada, uso em tablet no chão de fábrica | 🟡 / ✅ |
| Confiabilidade | Transações atômicas, movimentos de estoque imutáveis, migrações Alembic, backups automáticos com rotação, health check (`/api/health`) usado pelo Docker | Teste periódico de restauração, cópia de backup fora do servidor, alertas | 🟡 |
| Segurança | Login obrigatório, senha com hash e política mínima, bloqueio após 5 tentativas, limite por endereço IP, revogação das sessões ao trocar a senha, perfis com permissão por tela e ação, trilha de auditoria, cookie seguro em HTTPS, chave de API | MFA, criptografia do banco e dos backups em repouso | 🟡 / ✅ |
| Manutenibilidade | Código modular por domínio, cerca de 1150 testes de API e 100 testes da interface, CI no GitHub com medida de cobertura, black / ruff / mypy, revisão de código antes do merge, um PR por passo, decisões registradas em `docs/decisions/` | | ✅ |
| Flexibilidade (antiga portabilidade) | Docker, configuração por variáveis de ambiente, fuso horário de negócio configurável, coluna company_id em todas as tabelas, cenários de demo | Multiempresa na tela, outras moedas na venda | 🟡 |
| Segurança operacional (safety) | Passos críticos bloqueiam o report ou retêm o lote quando um valor sai do limite; lote retido não é usado nem vendido | | ✅ |

---

## 4. ISO/IEC 27001:2022 (segurança da informação)

A 27001 certifica a **empresa que opera o sistema** (a SkyTech como fornecedora e hospedeira, ou o cliente). O software não é certificado, mas precisa oferecer os controles do Anexo A que dependem dele.

| Controle do Anexo A | No PowerERP | Situação |
|---|---|---|
| 5.15 / 5.18 Controle de acesso e direitos de acesso | Perfis configuráveis, permissão por tela e ação, telas de administração só para ADMIN | ✅ |
| 8.2 Acesso privilegiado | ADMIN separado; histórico de mudanças dos perfis; ações administrativas na trilha de auditoria | 🟡 falta relatório de revisão de acessos |
| 8.5 Autenticação segura | Senha com hash e política mínima, bloqueio após tentativas, limite por IP, revogação de sessões, cookie de sessão assinado, HTTPS | 🟡 falta MFA |
| 8.13 Backup | Backups automáticos com rotação e download | 🟡 falta criptografia, cópia externa e teste de restauração |
| 8.15 / 8.16 Registro e monitoramento | Trilha de auditoria imutável (PR #58): logins com sucesso e falha, bloqueios, trocas de senha, acessos recusados e toda alteração feita pela API; tela Administration > Audit log com filtros e exportação | 🟡 faltam alertas automáticos |
| 8.24 Criptografia | HTTPS atrás do proxy | 🟡 falta criptografia do banco / backup em repouso |
| 8.25 a 8.29 Desenvolvimento seguro e testes | Revisão de código por PR, CI, testes automáticos | 🟡 falta varredura de dependências (pip-audit / Dependabot) |
| 8.32 Gestão de mudanças | Um PR por passo, migrações versionadas, aprovação antes do merge | ✅ |

Parte organizacional (política de segurança, análise de riscos, contratos, treinamento) fica fora do software e é da SkyTech ou do cliente.

---

## 5. ISO 9001:2015 (qualidade da empresa cliente)

O ERP dá suporte aos requisitos que precisam de registro e controle.

| Requisito | No PowerERP | Situação |
|---|---|---|
| 7.5 Informação documentada (controle de documentos) | Receitas com versões, aprovação (rascunho → revisão → aprovada → obsoleta), comparação e histórico | ✅ |
| 8.4 Controle de fornecedores externos | Cadastro de fornecedores e itens; 3-way match na fatura | ❌ falta avaliação de fornecedor e fornecedor aprovado por item |
| 8.5.1 Controle da produção | Passos com limites gravados no chão de fábrica, passos críticos, segunda assinatura, papel exigido; a ordem não é completada sem os passos obrigatórios | ✅ |
| 8.5.2 Identificação e rastreabilidade | Lote, série, validade, movimentos imutáveis, genealogia das ordens de produção, rastreio para trás e para frente (PR #57) | ✅ |
| 8.7 Saídas não conformes | Status do lote (liberado, retido, quarentena, rejeitado) e registro de não conformidade com disposição e ação corretiva (PR #59) | ✅ |
| 7.1.5 Recursos de medição (calibração) | Cadastro de recursos | ❌ falta controle de calibração de instrumentos |
| 7.2 Competência | | ⏳ P11 operadores e habilidades |
| 9.1 Monitoramento e medição | Painel de indicadores SCOR (PR #61) | ✅ |
| 10.2 Ação corretiva | Ação corretiva no desvio do passo e na não conformidade | 🟡 falta registro de reclamação de cliente e CAPA |

---

## 6. ISO 22000 / HACCP e SFCR (alimentos, Canadá)

Vale para clientes da área de alimentos, como a empresa de produtos de bordo do cenário de demonstração. A **SFCR** (Safe Food for Canadians Regulations, fiscalizada pela CFIA) exige rastreabilidade "um passo para trás e um passo para frente": de quem veio cada lote e para quem foi, com os registros guardados por **2 anos** e entregues à CFIA, quando pedido, em formato eletrônico que abra numa planilha. Também exige um plano de controle preventivo (PCP), que inclui o HACCP.

| Requisito | No PowerERP | Situação |
|---|---|---|
| Lote e validade dos produtos | Controle por lote / série / validade no produto, obrigatório nos movimentos | ✅ |
| Saída por validade | FEFO automático; lote vencido ou não liberado nunca é vendido nem usado | ✅ |
| Um passo para frente (para quem vendi) | Production > Lots and traceability: clientes (faturas menos notas de crédito), estoque e ordens abertas de um lote e de tudo que foi feito com ele | ✅ |
| Um passo para trás (de quem comprei) | A recepção grava o lote do fornecedor e dá entrada no estoque; o rastreio mostra a recepção, o fornecedor e o PO | ✅ |
| Genealogia interna (lotes de insumo → lote produzido) | As ordens de produção guardam os lotes usados e os lotes feitos | ✅ |
| Pontos críticos de controle, limites e monitoramento | Passos críticos com alvo, limites, frequência (uma vez, por lote, a cada N unidades ou minutos) e ação (bloquear, reter o lote, avisar), gravados com quem, quando e os limites da época | ✅ |
| Ações corretivas e verificação | Desvio exige a ação corretiva; segunda assinatura com a senha de outro usuário; não conformidades | ✅ |
| Alergênicos | | ❌ falta campo de alergênicos no produto, herdado pela receita e impresso |
| Recall (simulação e real) | Rastreio de um lote com exportação .xlsx em segundos e retenção de todos os lotes liberados do recall com um clique | ✅ |
| Retenção dos registros por 2 anos | Movimentos e registros nunca apagados; backups | 🟡 falta regra de retenção explícita para os registros de produção |

---

## 7. Lei 25 do Quebec (proteção de informações pessoais)

Não é ISO, mas é **obrigatória** para quem trata dados pessoais no Quebec. Mesmo no B2B o ERP guarda dados pessoais: nomes, e-mails e telefones dos contatos dos clientes e fornecedores, e os dados dos usuários (funcionários). O pacote da Lei 25 entrou no PR #62 (Administration > Personal data, só para administrador).

| Exigência | No PowerERP | Situação |
|---|---|---|
| Responsável pela proteção das informações pessoais | Registrado na política de privacidade do ERP; a nomeação é do cliente | ✅ |
| Confidencialidade por padrão e acesso mínimo | Perfis de acesso, telas escondidas, dados pessoais só para administrador | ✅ |
| Registro de incidentes de privacidade | Organizacional; a trilha de auditoria ajuda a investigar | 🟡 |
| Avaliação de impacto antes de enviar dados para fora do Quebec | A região de hospedagem fica registrada na política de privacidade. Hoje só existe o ambiente de demonstração; a produção será hospedada no Canadá | 🟡 escolher a região na publicação (de preferência ca-central-1, Montreal) e registrá-la na política de privacidade |
| Retenção e destruição | Prazo de retenção em meses; lista de usuários inativos e contatos sem atividade, com anonimização (individual ou de todos) | ✅ |
| Direito de acesso e portabilidade (desde set/2024) | Ficha da pessoa com exportação em Excel ou JSON | ✅ |
| Segurança adequada | Ver seção 4 | 🟡 / ✅ |

Relacionado: a **Carta da Língua Francesa (Lei 96)** pede software e documentos comerciais disponíveis em francês. O PowerERP tem telas, ajuda, descrições, faturas e exportações em francês. ✅

---

## 8. Próximos passos (por prioridade)

| # | Passo | Atende | Tamanho | Situação |
|---|---|---|---|---|
| 1 | Recepção dá entrada no estoque com lote do fornecedor, validade e localização | SCOR Source, SFCR, ISO 9001 8.5.2 | Pequeno | ✅ PR #54 |
| 2 | Ordens de produção (M3) com consumo de lotes e lote produzido, gerando a genealogia | SCOR Make, SFCR, HACCP, ISO 9001 | Grande | ✅ PRs #55 e #56 |
| 3 | Relatório de rastreabilidade e recall, exportado em planilha | SFCR, ISO 22000 | Médio | ✅ PR #57 |
| 4 | Trilha de auditoria e log de segurança, bloqueio após tentativas | ISO 27001 8.15 / 8.5, ISO 25010, Lei 25, ISO 9001 | Médio | ✅ PR #58 |
| 5 | Status do lote e registro de não conformidade | ISO 9001 8.7, HACCP, SCOR Return | Médio | ✅ PR #59 |
| 6 | Chão de fábrica (M4) gravando os passos críticos, desvios e ações corretivas | HACCP, ISO 22000, ISO 9001 8.5.1 | Grande | ✅ PR #60 (tela guiada no PR #83) |
| 7 | Painel de indicadores SCOR | SCOR métricas, ISO 9001 9.1 | Médio | ✅ PR #61 |
| 8 | **Pedido de venda** com data prometida, reserva e expedição | SCOR Deliver, métricas de confiabilidade e responsividade | Grande | ❌ |
| 9 | Pacote Lei 25 | Lei 25 | Pequeno | ✅ PR #62 |
| 10 | **Reforço de segurança**: MFA opcional, backup criptografado e externo, teste de restauração, varredura de dependências, relatório de revisão de acessos | ISO 27001, ISO 25010 confiabilidade | Médio | ❌ |
| 11 | **Alergênicos** no produto, herdados pela receita e impressos | SFCR, ISO 22000 | Pequeno | ❌ |
| 12 | **Avaliação de fornecedores** (entrega no prazo, qualidade) e fornecedor aprovado por item | ISO 9001 8.4, SCOR Source | Médio | ❌ |
| 13 | Mais tarde: MRP / plano mestre e previsão de demanda; RMA; calibração; reclamações e CAPA; retenção dos registros de produção | SCOR Plan e Return, ISO 9001 | Grande | ❌ |

**Sugestão de ordem:** 11 (alergênicos) → 8 (pedido de venda) → 12 → 10 → 13.

- O 11 é pequeno e fecha a última lacuna da SFCR para um cliente de alimentos.
- O 8 é o maior e libera as métricas de pedido perfeito e tempo de ciclo.
- O 10 pesa mais quando houver um cliente em produção hospedado pela SkyTech.

---

## 9. Como apresentar ao Mohamed

- Não prometer "certificação". Dizer "alinhado ao SCOR e à ISO/IEC 25010, com suporte à ISO 9001, ISO 22000/HACCP, SFCR e Lei 25".
- Mostrar a tabela da seção 1 (versão 1, hoje e depois dos próximos passos) e o plano da seção 8.
- Rastreabilidade da SFCR: pode ser demonstrada hoje, com o cenário de demonstração de produtos de bordo:
  1. Recepção com lote do fornecedor.
  2. Ordem de produção.
  3. Rastreio do lote para trás e para frente.
  4. Exportação em planilha.
  5. Retenção do recall.
- Perguntar ao Mohamed qual norma os clientes dele mais pedem (auditoria da CFIA, certificação FSSC 22000 / SQF, ISO 9001 de uma fábrica de metal). Isso define se o passo 8, o 10 ou o 12 vem primeiro.
