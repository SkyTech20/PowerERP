# PowerERP — Fábrica do zero com três depósitos: roteiro de testes

Roteiro para testar o ERP inteiro **começando do zero**, como um cliente novo: configuração da empresa (com logo), plano de contas e centros de custo, impostos, unidades, três depósitos com rua, prateleira e andar, fornecedores, produtos, receitas, compras, recepções, produção em duas etapas, qualidade, vendas, nota de crédito e rastreabilidade até o fornecedor.

A fábrica é a **Les Aliments Nordiques inc.**, de Lévis (QC). Ela compra fraises congeladas, açúcar, pectina e embalagens, cozinha uma **purée de fraises** (produto intermediário) e com ela faz **dois produtos finais**: confiture de fraises em pote de 250 ml e pâtes de fruits em sachet de 200 g.

| Depósito | Para quê | Locations (zona-rua-prateleira-andar) |
|---|---|---|
| **MP** | Matéria-prima e embalagens | R-A-01-1 a R-B-03-3 (2 ruas × 3 prateleiras × 3 andares = 18) + QUAI (recepção) |
| **INT** | Intermediário (purée) | T-A-01 a T-A-04 (4 tanques) |
| **PF** | Produtos finais | F-A-01-1 a F-B-04-2 (2 ruas × 4 prateleiras × 2 andares = 16) + EXPED (expedição) |

Os rótulos de tela estão em inglês, como aparecem no ERP com o botão **EN**. Os valores esperados foram conferidos no ERP em 2026-11-30, depois dos PRs #67 a #70. **Use sempre a data do dia** (o campo já vem com ela): o ERP recusa apontar produção numa data futura. Por isso as validades aparecem como "hoje + N dias".

**Antes de começar:** entre como administrador. O logo da empresa está pronto em [assets/aliments-nordiques-logo.png](../assets/aliments-nordiques-logo.png) (PNG transparente, 1200 × 400; a fonte em SVG está ao lado). Baixe o arquivo para o computador.

---

## 0. Começar do zero

| Passo | Esperado |
|---|---|
| **Administration > System settings**, card *Data*, **Clear all data** e confirmar | Mensagem "All data cleared." Usuários, perfis e configurações continuam. |
| **Inventory > Products**, **Suppliers**, **GL Accounts / Cost Centers** | Listas vazias. |
| **Inventory > Categories / units** | As **unidades padrão continuam** (são iguais para toda empresa): CM, DZ, G, H, KG, KM, L, LB, M, MG, MIN, ML, MM, UN, com as conversões padrão (1 KG = 1000 G, 1 DZ = 12 UN…). Categorias vazias. |

> Os números das ordens de produção, das não conformidades e das notas de crédito continuam de onde estavam (não se repetem nunca, nem depois de limpar). Anote o número que o ERP der e use-o nos passos seguintes. As faturas começam no número definido na empresa (5001); se este roteiro já foi feito antes, continuam depois da última (5003, 5004…).

## 1. A empresa e o logo

**Administration > System settings**, card *Company*

| Campo | Valor |
|---|---|
| *Name* | Aliments Nordiques |
| *Legal name* | Les Aliments Nordiques inc. |
| Endereço | 2400, boulevard de la Rive-Sud, Lévis, QC, G6W 6N9, CA |
| *Phone* / *E-mail* / *Website* | 418 555-0700 / factures@aliments-nordiques.ca / www.aliments-nordiques.ca |
| *Quebec enterprise number (NEQ)* | 1170000099 |
| *Invoice numbers start at* | 5001 |
| *Invoice note (French)* | Merci de votre confiance ! Paiement par virement : voir les coordonnées au verso. |
| *Invoice note (English)* | Thank you for your business! Payment by bank transfer: see the details overleaf. |

| Passo | Esperado |
|---|---|
| **Save** | "Company profile saved." |
| *Logo*: aparece "No logo". **Choose an image…** e escolher um arquivo .pdf ou .txt | Recusado: "This file is not an image the ERP can read (use PNG, JPEG, GIF or WebP)." |
| Escolher uma imagem de mais de 5 MB | Recusado: "The image is too big (5 MB at most)." |
| Escolher o arquivo `aliments-nordiques-logo.png` | "Logo saved." A prévia aparece; o botão vira **Change the logo…** e surge **Remove the logo**. Uma imagem grande é reduzida (cabe em 600 × 240) e girada conforme a foto. |
| Recarregar a página (F5) | O logo continua. |
| **Remove the logo**, confirmar, e depois escolher de novo | Some ("No logo") e volta. Deixe o logo para o resto do roteiro. |
| Ícone **?** do card | A ajuda explica onde o logo é impresso (faturas, notas de crédito e Excel de rastreabilidade). |

## 2. Plano de contas (GL accounts)

**General Ledger > GL Accounts / Cost Centers**, aba *GL accounts*, **New** para cada conta. Deixe *Type* em branco: o ERP sugere pelo primeiro dígito.

| Account | Description (French) | Description (English) | Requires a cost center |
|---|---|---|---|
| 1100 | Banque | Bank | |
| 1310 | Stock - matières premières | Inventory - raw materials | |
| 1320 | Stock - produits semi-finis | Inventory - semi-finished goods | |
| 1330 | Stock - produits finis | Inventory - finished goods | |
| 2100 | Comptes fournisseurs | Accounts payable | |
| 2310 | TPS à recevoir | GST receivable | |
| 2320 | TVQ à recevoir | QST receivable | |
| 2330 | TPS à payer | GST payable | |
| 2340 | TVQ à payer | QST payable | |
| 4100 | Ventes - confitures | Sales - jams | |
| 4200 | Ventes - confiseries | Sales - confectionery | |
| 5100 | Achats - matières premières | Purchases - raw materials | |
| 5110 | Achats - emballages | Purchases - packaging | |
| 5200 | Coût des produits vendus | Cost of goods sold | |
| 5700 | Entretien et réparations | Maintenance and repairs | ✔ |

| Passo | Esperado |
|---|---|
| Lista | 15 contas com o tipo em cor: 1xxx *Asset*, 2xxx *Liability*, 4xxx *Revenue*, 5xxx *Expense*. Filtros *Type* e *Active*. |
| Botão **EN**/**FR** | A descrição troca de idioma. |
| Abrir 5700 | *Requires a cost center* marcado. |
| Criar 1100 de novo | Recusado: código já existe. |

## 3. Centros de custo (departamento e subdepartamento)

O GL account e o centro de custo são **independentes**: um não fica dentro do outro. Eles só se encontram na linha de uma compra (fatura de fornecedor ou recepção): a conta diz **o quê** (ex.: 5700 manutenção), o centro de custo diz **quem** gastou (ex.: 200-210 cozinha).

Aba *Cost centers*:

| Department (CC1) | Sub-department (CC2) | Description (French) | Description (English) |
|---|---|---|---|
| 100 | | Administration | Administration |
| 200 | | Production | Production |
| 200 | 210 | Cuisson (purée) | Cooking (puree) |
| 200 | 220 | Remplissage et emballage | Filling and packing |
| 300 | | Entrepôts | Warehouses |
| 400 | | Ventes | Sales |
| 500 | | Qualité | Quality |

| Passo | Esperado |
|---|---|
| Para 210 e 220: abrir o 200 e usar **＋ Sub-department** | Formulário novo já com *Department* 200. |
| Lista | Em árvore: 200 Production e, abaixo, ↳ 210 e ↳ 220. |
| Criar 600 / 610 (subdepartamento sem o departamento) | "Create the department (CC1 alone) first, then its sub-departments." |
| Apagar o 200 | Recusado: ele tem subdepartamentos. |

## 4. Impostos

**Administration > Taxes**

| Passo | Valor / esperado |
|---|---|
| *Tax code* TPS | *Description (French)* Taxe sur les produits et services, *Description (English)* Goods and Services Tax, *Kind* GST, jurisdição CA, número 701234567 RT0001, GL cobrado 2330, GL recuperável 2310, 100 % recuperável, taxa 5 % desde 2008-01-01. |
| *Tax code* TVQ | *Description (French)* Taxe de vente du Québec, *Description (English)* Quebec Sales Tax, *Kind* PST, jurisdição QC, número 1201234567 TQ0001, GL 2340 / 2320, taxa 9,975 % desde 2013-01-01. |
| *Tax group* QC | Québec - TPS + TVQ, *Treatment* Taxable, linhas TPS e TVQ (sem imposto sobre imposto). |
| *Tax group* ZERO | Détaxé (aliments de base), *Treatment* Zero-rated, sem linhas. |
| Calcular 100,00 $ no grupo QC | TPS 5,00 + TVQ 9,98 = 114,98 $. |
| **Administration > System settings**, *Tax registration numbers* | Aparecem os números da TPS e da TVQ (saem na fatura). |

Na fatura impressa, a linha do imposto mostra a descrição, o código e a taxa: "Taxe sur les produits et services (TPS) 5 %". Se a descrição for só "TPS", sai "TPS (TPS) 5 %".

## 5. Unidades e categorias

**Inventory > Categories / units**

| Passo | Valor |
|---|---|
| Unidades | Nada a criar: KG (Kilogram), G (Gram) e UN (Unit) já existem, vindos do **Clear all data**. Conferir que estão ativas. |
| Conversão | 1 KG = 1000 G já existe. Criar de novo KG → G: recusado como duplicada. |
| Categorias | RAW Matières premières / Raw materials; PACK Emballages / Packaging; WIP Produits semi-finis / Semi-finished products; FG Produits finis / Finished products. |

## 6. Depósitos e locations (rua, prateleira, andar)

**Inventory > Warehouses / locations**, **New** para cada depósito (endereço da fábrica, *Type* Warehouse, *Uses locations* marcado):

| Code | Name (French) | Name (English) |
|---|---|---|
| MP | Entrepôt des matières premières | Raw materials warehouse |
| INT | Entrepôt des produits semi-finis | Semi-finished goods warehouse |
| PF | Entrepôt des produits finis | Finished goods warehouse |

| Passo | Esperado |
|---|---|
| Abrir MP | Duas abas: *Warehouse* e *Locations*. A aba *Locations* diz "No location yet…". |
| Aba *Locations*, card *Generate locations*: *Zone* R, *Aisle* A até B, *Rack* 01 até 03, *Level* 1 até 3, *Type* Reserve, **Preview** | "18 location(s) will be created.": R-A-01-1, R-A-01-2 … R-B-03-3. Nada é gravado ainda. |
| **Create** | 18 locations na lista da aba, na ordem de picking (10, 20, 30…). |
| **Create** de novo com os mesmos valores | Nenhuma nova: as 18 aparecem como já existentes. |
| *Aisle* de A até Z, *Rack* 01 até 99, *Level* 1 até 9 | Recusado: "Too many locations at once (2000 at most): make smaller ranges." |
| *Rack* de 03 até 01 | Recusado: "Invalid range: … the first one not after the last." |
| **New location** (na aba): QUAI, "Quai de réception", *Type* Receiving, *Several products* marcado, *Zone*, *Aisle*, *Rack* e *Level* vazios | Volta para a aba *Locations* do MP com QUAI na lista. **Back** de uma location sempre volta para o depósito. |
| Aba *Warehouse* do MP: abrir a lista de *Receiving location* | Só aparece QUAI: a lista mostra só locations do tipo *Receiving*, ativas e não bloqueadas. |
| *Receiving location* QUAI, **Save** | Gravado; volta para a lista de depósitos. |
| Abrir QUAI e trocar o *Type* para Reserve, **Save** | Recusado: "This location is the receiving or shipping location of its warehouse: it keeps its type…". Cancelar. |
| INT: *Zone* T, *Aisle* A, *Rack* 01 até 04, sem *Level*, *Type* Picking | 4 locations: T-A-01 a T-A-04. *Receiving location* fica **vazio** (não há location do tipo Receiving no INT; a produção sempre informa o tanque). |
| PF: *Zone* F, *Aisle* A até B, *Rack* 01 até 04, *Level* 1 até 2, *Type* Reserve | 16 locations: F-A-01-1 a F-B-04-2. |
| PF: **New location** EXPED, "Quai d'expédition", *Type* Shipping, sem zona/rua/prateleira/andar | *Shipping location* EXPED (a lista só mostra EXPED). *Receiving location* fica **vazio**: as prateleiras são Reserve e a produção informa a prateleira. |
| Se o INT ou o PF já tinham uma prateleira/tanque como *Receiving location* (versão antiga do roteiro) | O **Save** do depósito recusa: "This location is not of the right type…". Limpar o campo e salvar. |
| Depósito com mais de 10 locations | Aparece a caixa de busca: digitar "B-02" filtra a lista. |

## 7. Fornecedores

**Accounts Payable > Suppliers**, todos em QC, CA, *Payment term* n30 (net 30 jours):

| Code | Name | Endereço | TPS number | TVQ number |
|---|---|---|---|---|
| FERME-ORLEANS | Ferme de l'île d'Orléans | 1830, chemin Royal, Saint-Laurent-de-l'Île-d'Orléans, G0A 3Z0 | 811111111RT0001 | 1211111111TQ0001 |
| SUCRES-LAUR | Sucres Laurentiens inc. | 500, rue des Raffineurs, Montréal, H1B 2C3 | 822222222RT0001 | 1222222222TQ0001 |
| EMBAL-QC | Emballages Québec ltée | 75, rue Industrielle, Saint-Hyacinthe, J2R 1C4 | 833333333RT0001 | 1233333333TQ0001 |

## 8. Produtos

**Inventory > Products > + New**. Cadastre **um produto de cada vez**, seguindo as abas da esquerda para a direita; cada tabela abaixo é uma aba. Só preencha o que está nas tabelas; o resto fica como vem. Salve no fim (**Save**) e passe para o próximo produto.

Atenção ao que vem marcado por padrão e precisa ser trocado: unidades em UN (os de KG precisam de KG nas três), grupos de taxa QC, *Can be sold* e *Can be purchased* marcados, *Stock out order* Automatic.

**1. General**

*Status* Active, *Product or service* Product, *Stock type* Physical (já vêm assim).

| Code | Category | Class | Description (FR) | Description (EN) |
|---|---|---|---|---|
| FRAISE-IQF | RAW | Raw material | Fraises surgelées IQF | Frozen IQF strawberries |
| SUCRE | RAW | Raw material | Sucre granulé | Granulated sugar |
| PECTINE | RAW | Raw material | Pectine de pomme | Apple pectin |
| POT-250 | PACK | Raw material | Pot en verre 250 ml | Glass jar 250 ml |
| COUV-63 | PACK | Raw material | Couvercle 63 mm | Lid 63 mm |
| ETIQ-CONF | PACK | Raw material | Étiquette confiture | Jam label |
| SACHET-200 | PACK | Raw material | Sachet refermable 200 g | Resealable pouch 200 g |
| PUREE-FRAISE | WIP | Kit / assembly | Purée de fraises cuite | Cooked strawberry puree |
| CONF-FRAISE-250 | FG | Finished product | Confiture de fraises, pot 250 ml | Strawberry jam, 250 ml jar |
| PATE-FRUIT-200 | FG | Finished product | Pâtes de fruits aux fraises, sachet 200 g | Strawberry fruit jellies, 200 g pouch |

**2. Units and dimensions**

Sem conversões no produto (as gerais da seção 5 bastam). Peso e dimensões em branco.

| Code | Stock unit | Purchase unit | Sales unit |
|---|---|---|---|
| FRAISE-IQF | KG | KG | KG |
| SUCRE | KG | KG | KG |
| PECTINE | KG | KG | KG |
| POT-250 | UN | UN | UN |
| COUV-63 | UN | UN | UN |
| ETIQ-CONF | UN | UN | UN |
| SACHET-200 | UN | UN | UN |
| PUREE-FRAISE | KG | KG | KG |
| CONF-FRAISE-250 | UN | UN | UN |
| PATE-FRUIT-200 | UN | UN | UN |

**3. Costs and prices**

*Costing method* Moving average, *Currency* CAD (já vêm assim). *Standard cost* = preço do fornecedor; *Price 1 (list)* só nos produtos finais.

| Code | Standard cost | Price 1 (list) |
|---|---|---|
| FRAISE-IQF | 4,20 | — |
| SUCRE | 1,10 | — |
| PECTINE | 18,00 | — |
| POT-250 | 0,38 | — |
| COUV-63 | 0,09 | — |
| ETIQ-CONF | 0,04 | — |
| SACHET-200 | 0,12 | — |
| PUREE-FRAISE | — | — |
| CONF-FRAISE-250 | — | 4,25 |
| PATE-FRUIT-200 | — | 5,50 |

**4. Taxes and accounting**

As contas são escolhidas na lista do plano de contas (seção 2). *Cost center* em branco.

| Code | Sales tax group | Purchase tax group | GL - sales | GL - purchases / expenses | GL - inventory | GL - cost of sales |
|---|---|---|---|---|---|---|
| FRAISE-IQF | ZERO | ZERO | — | 5100 | 1310 | — |
| SUCRE | ZERO | ZERO | — | 5100 | 1310 | — |
| PECTINE | ZERO | ZERO | — | 5100 | 1310 | — |
| POT-250 | QC | QC | — | 5110 | 1310 | — |
| COUV-63 | QC | QC | — | 5110 | 1310 | — |
| ETIQ-CONF | QC | QC | — | 5110 | 1310 | — |
| SACHET-200 | QC | QC | — | 5110 | 1310 | — |
| PUREE-FRAISE | ZERO | ZERO | — | — | 1320 | — |
| CONF-FRAISE-250 | ZERO | ZERO | 4100 | — | 1330 | 5200 |
| PATE-FRUIT-200 | QC | QC | 4200 | — | 1330 | 5200 |

**5. Inventory**

*Stocked* marcado (já vem). *ABC class* e *Serial numbers* sem mudar.

| Code | Default warehouse | Shelf life (days) | Lot numbers | Expiry date | Stock out order |
|---|---|---|---|---|---|
| FRAISE-IQF | MP | 365 | sim | sim | FEFO |
| SUCRE | MP | 730 | sim | sim | FEFO |
| PECTINE | MP | 730 | sim | sim | FEFO |
| POT-250 | MP | 0 | não | não | Automatic |
| COUV-63 | MP | 0 | não | não | Automatic |
| ETIQ-CONF | MP | 0 | não | não | Automatic |
| SACHET-200 | MP | 0 | não | não | Automatic |
| PUREE-FRAISE | INT | 30 | sim | sim | FEFO |
| CONF-FRAISE-250 | PF | 540 | sim | sim | FEFO |
| PATE-FRUIT-200 | PF | 365 | sim | sim | FEFO |

**6. Sales and logistics**

*PO required* fica como vem; o resto em branco.

| Code | Can be sold | Can be purchased |
|---|---|---|
| FRAISE-IQF | não | sim |
| SUCRE | não | sim |
| PECTINE | não | sim |
| POT-250 | não | sim |
| COUV-63 | não | sim |
| ETIQ-CONF | não | sim |
| SACHET-200 | não | sim |
| PUREE-FRAISE | não | não |
| CONF-FRAISE-250 | sim | não |
| PATE-FRUIT-200 | sim | não |

**7. Suppliers**

Uma linha, só nas matérias-primas: *Currency* CAD, *Lead time (days)* 5, *Preferred* marcado. PUREE-FRAISE e os produtos finais não têm fornecedor.

| Code | Supplier code | Price |
|---|---|---|
| FRAISE-IQF | FERME-ORLEANS | 4,20 |
| SUCRE | SUCRES-LAUR | 1,10 |
| PECTINE | SUCRES-LAUR | 18,00 |
| POT-250 | EMBAL-QC | 0,38 |
| COUV-63 | EMBAL-QC | 0,09 |
| ETIQ-CONF | EMBAL-QC | 0,04 |
| SACHET-200 | EMBAL-QC | 0,12 |

**8. Stock**: só consulta (vazio até a primeira recepção).

**9. Manufacturing**: só para PUREE-FRAISE, CONF-FRAISE-250 e PATE-FRUIT-200, **depois de salvar** o produto (o **Save** volta para a lista: abra o produto de novo). Clique em **+ Add the manufacturing data**: *Make or buy* = Make, *Traceability* = By lot, **Save** (volta para *Production > Manufactured items*). Reaberto o produto, a aba mostra Make e By lot. Nas matérias-primas a aba fica sem dados (não se fabricam).

| Passo | Esperado |
|---|---|
| Lista | 10 produtos. |
| Num produto, *GL - inventory* 9999 | Só aceita contas que existem (lista do plano de contas). |
| **Production > Manufactured items** | Os 3 produtos fabricados, *Make or buy* Make, rastreio por lote. |

## 9. Chão de fábrica e receitas

**Production > Calendars**: USINE-1X5, "Usine : 1 équipe, lundi au vendredi", segunda a sexta, turno JOUR 07:00–15:30, 30 min de pausa.

**Production > Work centers > + New**, na ordem da tela. *Type* Machines, *Calendar* USINE-1X5; *Finite capacity*, *Efficiency %* 100, *Utilization %* 100, *Queue time* e *Move time* 0 ficam como vêm. *Staging location*, *Output location* e *Notes* ficam vazios.

| Code | Description (French) | Description (English) | Setup rate / h | Run rate / h | Overhead rate / h | Cost center | Warehouse |
|---|---|---|---|---|---|---|---|
| CUISSON | Marmites de cuisson | Cooking kettles | 40 | 40 | 15 | 200-210 | INT |
| REMPLISSAGE | Ligne de remplissage | Filling line | 35 | 35 | 15 | 200-220 | PF |

**Production > Standard operations > + New**, na ordem da tela. Em todas: *Subcontracted* desmarcado, *Capability* vazio, *Time given in* **min / lot** (vem *min / unit*: trocar), *Reporting point* marcado, *Instruction* vazia.

| Code | Description (French) | Description (English) | Work center | Run time | Setup (min) | Crew |
|---|---|---|---|---|---|---|
| CUIRE | Cuire la purée | Cook the puree | CUISSON | 90 | 20 | 1 |
| REMPLIR | Remplir et capsuler les pots | Fill and cap the jars | REMPLISSAGE | 60 | 15 | 2 |
| MOULER | Couler, sécher et ensacher | Pour, dry and bag | REMPLISSAGE | 120 | 15 | 2 |

**Production > Manufactured items**: os 3 produtos fabricados já foram feitos na aba *Manufacturing* (seção 8).

**Production > Recipes > + New**: uma receita de cada vez, seguindo as abas da esquerda para a direita. Na lista de produtos de cada tabela, faça só a linha da receita que está cadastrando. Depois do **Save** a receita fica aberta: **Submit for review** e depois **Approve**.

**1. General**: *Revision* A, *Process type* **Batch** (vem *Discrete*: trocar), *Reason for this version* "Première version", *Yield %* 100. *Description*, *Valid from/until*, *Minimum/Maximum batch* vazios, *Issue lot-controlled materials before reporting* desmarcado.

| Product | Base quantity | Unit | Notes |
|---|---|---|---|
| PUREE-FRAISE | 100 | KG | 100 kg de purée : 105 kg de fraises (5 % d'évaporation). |
| CONF-FRAISE-250 | 100 | UN | 100 pots de 250 ml. |
| PATE-FRUIT-200 | 100 | UN | 100 sachets de 200 g. |

**2. Operations**: **+ Add line**, só *Op.* e *Operation*; o resto fica vazio e o **Save** copia da operação padrão (work center, setup, *min / lot*, run time, crew).

| Product | Op. | Operation |
|---|---|---|
| PUREE-FRAISE | 10 | CUIRE |
| CONF-FRAISE-250 | 10 | REMPLIR |
| PATE-FRUIT-200 | 10 | MOULER |

**3. Materials**: **+ Add line** para cada componente. Todos na *Op.* 10, *Scrap %* vazio, *Fixed* desmarcado. *Warehouse* vazio: a ordem de produção tira cada material do depósito padrão do próprio material (MP; a purée do INT). Só se preenche quando o material sai de outro depósito.

| Product | Seq. | Component | Quantity | Unit | Issue |
|---|---|---|---|---|---|
| PUREE-FRAISE | 10 | FRAISE-IQF | 105 | KG | Manual |
| CONF-FRAISE-250 | 10 | PUREE-FRAISE | 15 | KG | Manual |
| | 20 | SUCRE | 12 | KG | Manual |
| | 30 | PECTINE | **300** | **G** | Manual |
| | 40 | POT-250 | 100 | UN | Backflush |
| | 50 | COUV-63 | 100 | UN | Backflush |
| | 60 | ETIQ-CONF | 100 | UN | Backflush |
| PATE-FRUIT-200 | 10 | PUREE-FRAISE | 10 | KG | Manual |
| | 20 | SUCRE | 11 | KG | Manual |
| | 30 | PECTINE | **600** | **G** | Manual |
| | 40 | SACHET-200 | 100 | UN | Backflush |

**4. Steps**: **+ Add step**, *Operation* 10. *Instruction*, *Attachment*, *Condition* vazios, *Second signature* desmarcado. PATE-FRUIT-200 não tem passos.

| Product | Step | Step kind | Title (French) | Title (English) | O que preencher no tipo |
|---|---|---|---|---|---|
| PUREE-FRAISE | 10 | Add material | Verser les fraises (lire le lot) | Pour the strawberries (scan the lot) | *Material* 10 (FRAISE-IQF) |
| | 20 | Measure | Température de cuisson (85 °C ou plus) | Cooking temperature (85 °C or more) | *Value code* TEMP_CUISSON, *Value type* Number, *Required*, *Unit* °C, *Min* 85, *Target* 90, *Max* 98, **Critical**, *If out of limits* **Hold the lot**; *Frequency* Each lot |
| CONF-FRAISE-250 | 10 | Measure | Brix de la confiture (61 à 65) | Jam Brix (61 to 65) | *Value code* BRIX, Number, *Required*, *Unit* °Bx, *Min* 61, *Target* 63, *Max* 65, **Critical**, *If out of limits* **Block**; *Frequency* Once |
| | 20 | Check | Pots bien scellés | Jars well sealed | *Required*, **Critical**, *If out of limits* **Block**; *Frequency* Once |

**5. Co-products and by-products**: nenhum.

| Passo | Esperado |
|---|---|
| PECTINE em G, sendo o estoque em KG | Aceito por causa da conversão 1 KG = 1000 G (na ordem vira 0,3 KG). |
| Custo da receita PUREE-FRAISE (100 KG) | Materiais 441,00 $ (105 × 4,20), operações 95,83 $, total 536,83 $ = 5,3683 / KG. |
| Lista de receitas | As três *Approved*. |

## 10. Compras e recepções

**Purchasing > Purchase orders** (data de hoje):

| PO | Fornecedor | Linhas | Subtotal | TPS / TVQ | Total |
|---|---|---|---|---|---|
| PO-1001 | FERME-ORLEANS | FRAISE-IQF 400 KG × 4,20 | 1 680,00 $ | 0 / 0 (grupo ZERO) | 1 680,00 $ |
| PO-1002 | SUCRES-LAUR | SUCRE 500 KG × 1,10; PECTINE 10 KG × 18,00 | 730,00 $ | 0 / 0 (grupo ZERO) | 730,00 $ |
| PO-1003 | EMBAL-QC | POT-250 1200 × 0,38; COUV-63 1200 × 0,09; ETIQ-CONF 1200 × 0,04; SACHET-200 600 × 0,12 | 684,00 $ | 34,20 / 68,23 (grupo QC) | 786,43 $ |

As taxas vêm do *Purchase tax group* de cada produto (decisão 0023): morango, açúcar e pectina estão no ZERO, as embalagens no QC. A recepção 700001 também fica sem TPS/TVQ (total 1 680,00 $).

**Purchasing > Receptions** (data de hoje, *Warehouse* MP). Em cada linha digite a *Location* e o *Supplier lot*; deixe *Lot* (Automatic), *Expiry*, *GL*, *CC1* e *CC2* vazios: o ERP propõe lote e validade no **Check**.

| Reception | PO | Linhas (location, lote do fornecedor) |
|---|---|---|
| 700001 | PO-1001 | FRAISE-IQF 200 KG em R-A-01-1 (IO-2611-A) e mais 200 KG em R-A-01-2 (IO-2611-B) |
| 700002 | PO-1002 | SUCRE 500 KG em R-A-02-1 (SL-88231); PECTINE 10 KG em R-A-02-2 (PC-5512) |
| 700003 | PO-1003 | POT-250 em R-B-01-1, COUV-63 em R-B-01-2, ETIQ-CONF em R-B-01-3, SACHET-200 em R-B-02-1 |

| Passo | Esperado |
|---|---|
| Linha da recepção: *CC1* 999 | "Unknown or inactive cost center on a line". O campo só lista centros ativos; *CC2* só lista os do departamento escolhido. Depois deixe vazio. |
| **Check** da 700001 | Sem problemas: lotes 700001-1 e 700001-2, validade hoje + 365 dias, 4,20 $/KG. |
| Em **cada** recepção: **Save**, depois **Check** e depois **Put in stock** | O **Save** só grava (a recepção mostra *Not in stock yet*). O estoque só entra com o **Put in stock**; sem ele a ordem de produção fica sem material. |
| **Inventory > Stock on hand** | Cada lote na sua location: FRAISE-IQF 200 em R-A-01-1 e 200 em R-A-01-2, SUCRE 500, PECTINE 10, potes, tampas e etiquetas 1200, sachets 600. |
| **Inventory > Products**, FRAISE-IQF | Custo médio **4,20 $** (as duas linhas do mesmo produto na mesma recepção mantêm a média). |
| **Inventory > Inventory valuation** | 3 094,00 $ (1 680 + 730 + 684). |

**Accounts Payable > Invoices > + New**: a fatura de cada fornecedor, que chega depois da mercadoria. Ela fecha o ciclo PO → recepção → fatura (é o que o fornecedor vai receber). *Invoice date* hoje, *Currency* CAD, *Status* Approved. Uma linha por produto, com *Item*, *Qty* e *Unit cost* iguais aos da recepção, *GL* a conta de compra do produto (seção 8), CC1/CC2 vazios e *Reception* o número da recepção. *TPS* e *TVQ* digitados como na recepção.

| Supplier code | Invoice number | PO number | Linhas (Item, Qty × Unit cost, GL) | Reception | TPS / TVQ | Invoice total |
|---|---|---|---|---|---|---|
| FERME-ORLEANS | FO-88412 | PO-1001 | FRAISE-IQF 400 × 4,20, 5100 | 700001 | 0 / 0 | 1 680,00 $ |
| SUCRES-LAUR | SL-20931 | PO-1002 | SUCRE 500 × 1,10, 5100; PECTINE 10 × 18,00, 5100 | 700002 | 0 / 0 | 730,00 $ |
| EMBAL-QC | EQ-5577 | PO-1003 | POT-250 1200 × 0,38; COUV-63 1200 × 0,09; ETIQ-CONF 1200 × 0,04; SACHET-200 600 × 0,12; todas 5110 | 700003 | 34,20 / 68,23 | 786,43 $ |

| Passo | Esperado |
|---|---|
| Comparar cada fatura com a sua recepção | Mesmas quantidades, preços e total (1 680,00 / 730,00 / 786,43 $). |
| **Accounts Payable > Invoices** | As 3 faturas, *Approved*. A fatura não mexe no estoque nem no custo médio (isso já veio da recepção). |

## 11. Fatura de fornecedor: conta e centro de custo

O objetivo é testar a regra da seção 2: uma conta com *Requires a cost center* (5700) só é aceita numa linha que tenha o centro de custo (CC1, e CC2 se quiser o subdepartamento). É uma despesa sem produto: o conserto de um equipamento.

**Accounts Payable > Invoices > + New**:

| Campo | Valor |
|---|---|
| *Supplier code* | SUCRES-LAUR |
| *Invoice number* | F-2611-01 |
| *Invoice date*, *Status*, *Currency* | como vêm (hoje, Draft, CAD) |
| *PO number* | vazio |
| Linha: *Item* | vazio (não é produto) |
| *Description* | Réparation brûleur |
| *Qty* / *Unit cost* | 1 / 250,00 |
| *GL* | 5700 — Entretien et réparations |
| *CC1* / *CC2* / *Reception* | vazios por enquanto |
| *Freight*, *TPS*, *TVQ* | 0 |

| Passo | Esperado |
|---|---|
| **Save** com *CC1* vazio | Recusado: "This GL account requires a cost center on the line (1: 5700)": linha 1, conta 5700. |
| Escolher *CC1* 200 e abrir a lista *CC2* | Mostra só 210 e 220 (os subdepartamentos do 200). |
| *CC1* 200, *CC2* 210, **Save** | Gravado; volta para a lista de faturas. |
| **General Ledger > GL Accounts / Cost Centers**, aba *Cost centers*: desativar o 500 (*Active* desmarcado); abrir a fatura e a lista *CC1* da linha | O 500 não aparece mais. Reative o 500 depois. |

## 12. Produção da purée (INT) e o desvio de temperatura

**Production > Production orders > + New**: PUREE-FRAISE 100 KG, *Warehouse* INT, *Start* e *Due* hoje (use sempre a data do dia).

| Passo | Esperado |
|---|---|
| Card *Materials* | FRAISE-IQF 105 KG do MP. Custo estimado 536,83 $ (5,3683 / KG). |
| **Save**, **Release** | A ordem abre na aba **Shop floor**: barra de progresso *1 Materials*, *2 Recipe steps*, *3 Production 0 / 100 KG*, *4 Complete*. |
| Card *1*, **Issue what is left** | A janela mostra 105 KG do lote 700001-1 (R-A-01-1). |
| **Confirm the issue** | Materiais consumidos; o card vira uma linha "✓ All materials issued". |
| Passo 10 (verser) e passo 20 temperatura **92** | Dentro do limite. |
| Card *3 Report the production*: o INT não tem localização de recepção: quando o PUREE-FRAISE também não tem localização padrão lá, os campos lote / validade / localização / data já vêm abertos com o aviso "No default or receiving location in this warehouse…"; **Report** sem localização marca *Location* em vermelho. Depois *Quantity made* 100, *Location* T-A-01, **Report** | Lote MO&lt;n&gt; (ex.: MO16), validade hoje + 30 dias, custo 5,3683 / KG. |
| Card *3* depois do Report | O card vira uma linha "✓ 100 KG made" com **Report more ▸**; um clique reabre o formulário, *Quantity made* vazio. |
| Card *4 Complete*: **Complete the order**, depois **Close** | Custo real 536,83 $ (aba *Lots & cost*): materiais 441,00 + operações 95,83. |
| Segunda ordem igual; temperatura **81** sem comentário | "The value is out of its limits: write the corrective action". |
| Temperatura **81** com o comentário "Brûleur 2 en panne"; **Report** 98 KG em T-A-02 | O passo fica em desvio e o lote novo vai **automaticamente para *On hold***. Os lotes usados: 95 KG do 700001-1 e 10 KG do 700001-2 (FEFO). |
| Card *4 Complete* | Sem botão: "Before completing: … critical steps out of their limits". O **Complete** do alto é recusado: "Required steps of the recipe are not done yet" (10/20 Cooking temperature). A ordem fica *In progress* até a qualidade decidir (seção 13 e fim da 14). |
| **Quality > Lot status** | O lote da 2ª ordem *On hold*, motivo "Order &lt;n&gt;, step 10/20 Cooking temperature (85 °C or more): 81 °C". |

## 13. Qualidade: não conformidade

**Quality > Nonconformances**, **New**:

| Campo | Valor |
|---|---|
| *Source* / *Ref* | Production / o lote da 2ª ordem |
| *Product* / *Lot* / *Qty* | PUREE-FRAISE / MO&lt;n&gt; / 98 KG |
| *Severity* | Major |
| *Description* | Température de cuisson 81 °C (minimum 85 °C). |
| *Cause* | Brûleur 2 en panne. |
| *Disposition* | Rework |
| *Action* | Brûleur réparé; purée recuite à 90 °C; vérification du brûleur ajoutée à l'entretien hebdomadaire. |

| Passo | Esperado |
|---|---|
| **Save** | NC aberta, com número. O lote continua *On hold* enquanto a purée não é recozida (fim da seção 14). |

## 14. Produtos finais (PF)

| Ordem | Passos | Esperado |
|---|---|---|
| CONF-FRAISE-250 100 UN, *Warehouse* PF | Materiais | PUREE-FRAISE 15 KG do INT, SUCRE 12 KG, PECTINE 0,3 KG, potes, tampas e etiquetas 100 UN. Custo estimado 208,87 $. |
| | **Issue what is left** (aba Shop floor) | A janela mostra a purée saindo do lote **bom** (o da 1ª ordem, em T-A-01). O lote retido nunca é usado. |
| | **Confirm the issue**; Brix 60 sem comentário | "The value is out of its limits: write the corrective action". Com o comentário "Trop liquide" grava, mas o **Report** recusa: "A critical step is out of its limits: record it again within its limits first". |
| | Brix 63; *Pots bien scellés* = Yes; **Report** 100 em F-A-01-1 | Lote MO&lt;n&gt;, validade hoje + 540 dias. Potes, tampas e etiquetas saem sozinhos (*backflush*). |
| | **Complete the order**, **Close** | Real 208,87 $: materiais 150,12 + operações 58,75 = 2,0887 / UN. |
| PATE-FRUIT-200 100 UN, PF | **Report** 100 em F-B-01-1 | Validade hoje + 365 dias. Real 197,33 $: materiais 88,58 + operações 108,75 = 1,9733 / UN. |
| Voltar à 2ª ordem de purée (recozida) | Passo 20: temperatura **90** com o comentário "Purée recuite après réparation du brûleur" | Passo *done*. O lote continua *On hold*: só a qualidade libera. |
| | **Complete**, **Close** | Custo real 534,91 $ = 5,4583 / KG (98 KG feitos). |
| **Quality > Lot status**, o lote da 2ª ordem | *Released* com o motivo "NC &lt;n&gt; : purée recuite à 90 °C, conforme." | Histórico: Released → On hold → Released. |
| **Quality > Nonconformances**, **Close** da NC | | *Closed*, *Disposition* Rework. |
| **Inventory > Stock on hand**, depósito PF | | Geleia 100 em F-A-01-1, pâtes de fruits 100 em F-B-01-1. No INT: purée da 1ª ordem 75 KG (100 − 15 − 10) e a da 2ª, liberada, 98 KG. No MP: FRAISE-IQF 190 KG (lote 700001-2), SUCRE 477, PECTINE 9,1, potes/tampas/etiquetas 1100, sachets 500. |

## 15. Clientes e lista de preços

**Sales > Price lists > + New**, aba por aba:

**1. General**: *Code* **GROCERS**, *Description (French)* **Épiceries**, *Description (English)* **Grocers**. *Valid from* e *Valid to* vazios (vale sempre), *Active* marcado, *Notes* vazio.

**2. Prices**: **+ Add line** para cada linha. *Unit* vazio (a unidade de venda do produto, UN) e *Discount %* vazio. Duas linhas da geleia: o preço cai para 3,75 a partir de 48 potes.

| Product | From qty | Unit price |
|---|---|---|
| CONF-FRAISE-250 | 1 | 3,95 |
| CONF-FRAISE-250 | 48 | 3,75 |
| PATE-FRUIT-200 | 1 | 4,95 |

**3. Discounts by category**: nenhuma linha. **Save**.

Os clientes com essa lista (*Price list* GROCERS no cliente) pagam estes preços; os outros pagam o *Price 1 (list)* do produto (4,25 e 5,50).

**Sales > Customers > + New**, aba por aba (um cliente de cada vez):

**1. General**, na ordem da tela. *Active* marcado; *Address line 2*, *Phone*, *Tax exemption no.*, *Payment term*, *Term description*, *Discount %* e *Notes* vazios.

| Campo | EPICERIE-BEAUCE | CAFE-VIEUX-QC |
|---|---|---|
| *Code* | EPICERIE-BEAUCE | CAFE-VIEUX-QC |
| *Name* | Épicerie de la Beauce | Café du Vieux-Québec |
| *Legal name* | Épicerie de la Beauce inc. | (vazio) |
| *Invoice language* | French | English |
| *Address line 1* | 120, avenue du Palais | 35, rue Saint-Louis |
| *City* / *Province / State* / *Country* / *Postal code* | Saint-Joseph-de-Beauce / QC / CA / G0S 2V0 | Québec / QC / CA / G1R 3Z2 |
| *E-mail* | comptes@epicerie-beauce.ca | admin@cafevieuxqc.ca |
| *Tax group* | QC | QC |
| *Price list* | GROCERS | (vazio: paga o *Price 1* do produto) |
| *Shipping warehouse* | **PF** | **PF** |

**2. Ship-to addresses** e **3. Contacts**: nenhuma linha (a fatura vai para o *E-mail* do cliente). **Save**.

## 16. Vendas, impressão com logo e nota de crédito

**Sales > Invoices > + New**, uma fatura de cada vez.

**1. General**, na ordem da tela. *Date* hoje (já vem), *Customer PO*, *Ship to*, *Payment term*, *Term description* e *Notes* vazios. *Tax group*, *Shipping warehouse* e *Invoice language* vêm do cliente.

| Campo | Fatura 1 | Fatura 2 |
|---|---|---|
| *Customer* | EPICERIE-BEAUCE | CAFE-VIEUX-QC |
| *Tax group* (só leitura) | QC | QC |
| *Shipping warehouse* | PF | PF |
| *Invoice language* | French | English |

**2. Lines**: **+ Add line** para cada produto. Só *Product* e *Quantity*: *Description*, *Unit* (UN), *Unit price*, *Tax* e as contas vêm do produto e da lista de preços. *Discount %* vazio.

| Fatura | Product | Quantity | Unit price | Amount | Tax |
|---|---|---|---|---|---|
| 1 EPICERIE-BEAUCE | CONF-FRAISE-250 | 48 | 3,75 (lista GROCERS, faixa de 48) | 180,00 | ZERO |
| | PATE-FRUIT-200 | 24 | 4,95 (lista GROCERS) | 118,80 | QC |
| 2 CAFE-VIEUX-QC | CONF-FRAISE-250 | 12 | 4,25 (*Price 1* do produto) | 51,00 | ZERO |
| | PATE-FRUIT-200 | 6 | 5,50 (*Price 1* do produto) | 33,00 | QC |

A geleia é alimento básico (ZERO): sem TPS/TVQ. As pâtes de fruits pagam TPS 5 % e TVQ 9,975 %.

**3. Card *Totals*** e botões, na ordem:

| Passo | Fatura 1 (EPICERIE-BEAUCE) | Fatura 2 (CAFE-VIEUX-QC) |
|---|---|---|
| *Totals* | Subtotal 298,80, TPS 5,94, TVQ 11,85, **Total 316,59 $** | Subtotal 84,00, TPS 1,65, TVQ 3,29, **Total 88,94 $** |
| **Save** | A fatura fica aberta em rascunho; aparecem **Print**, **Check** e **Post**. | Igual. |
| **Check** | Card *Stock to take out*: "Ready to post: nothing to fix."; geleia do lote em F-A-01-1, pâtes do lote em F-B-01-1. | Igual, dos mesmos lotes. |
| **Post** (confirmar) | Número **5001** (ou o seguinte, ver seção 0). *Cost of goods sold* 147,62 $ (48 × 2,0887 + 24 × 1,9733). A fatura fica travada. | Número **5002**. |
| **Print** | Logo no canto, ao lado do nome da empresa; texto em francês; números de TPS e TVQ; a nota da fatura em francês (seção 1). | Em inglês, com o logo e a nota em inglês. |

**Nota de crédito**: abrir a 5001 e clicar em **Credit note** (confirmar). Abre uma nota de crédito em rascunho com todas as linhas da fatura.

| Passo | Esperado |
|---|---|
| Apagar a linha das pâtes; na geleia, *Quantity* **2** e *Return* desmarcado (potes quebrados: não voltam ao estoque) | *Invoice credited* 5001. *Totals*: 7,50 $, sem imposto. |
| **Save**, **Post** | Número NC-&lt;n&gt;. Nenhum estoque volta. |
| **Print** | "Note de crédit" em francês, com o logo. |

**Inventory > Stock on hand**, depósito PF: geleia 40 (100 − 48 − 12), pâtes 70 (100 − 24 − 6).

## 17. Rastreabilidade até o fornecedor (com logo no Excel)

**Production > Lots and traceability**

| Passo | Esperado |
|---|---|
| FRAISE-IQF, lote 700001-1 | *Origin*: recepção 700001, PO-1001, FERME-ORLEANS, lote do fornecedor IO-2611-A. Movimentos: entrada 200, saídas 105 e 95 para as duas ordens de purée. |
| *Uses* / *Customers* | A purée dos dois lotes, a geleia e as pâtes, e os clientes EPICERIE-BEAUCE e CAFE-VIEUX-QC (recall). |
| Lote da geleia | Volta à purée boa e daí à fraise 700001-1 e ao fornecedor. |
| **Export** (Excel) | A planilha *Summary* abre com o **logo** no topo, acima do resumo. |
| *Uses*, o lote da 2ª ordem de purée | Ainda sem uso: ela foi liberada depois da geleia e das pâtes. |

## 18. Ajuda das telas

| Passo | Esperado |
|---|---|
| **?** em *System settings* | Item *Logo*. |
| **?** em *Warehouses / locations* | Aba *Locations*, busca, gerador (*Zone*, *Aisle*, *Rack*, *Level*, *Bin*, de/até, prévia). |
| **?** em *GL Accounts / Cost Centers* | Explica *Type*, *Requires a cost center*, departamento e subdepartamento, e que conta e centro de custo se encontram só nas linhas de compra. |
| Botão **FR** | Mesmas ajudas em francês. |
