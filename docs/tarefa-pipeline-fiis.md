**Título:** Pipeline de Ingestão e Armazenamento de Dados de FIIs (APIs + Relatórios Gerenciais)

**História de Usuário (User Story):**
**Como** investidor de longo prazo focado em dividendos e análise fundamentalista,

**Quero** um pipeline automatizado que colete dados estruturados de FIIs via APIs gratuitas e extraia informações qualitativas dos relatórios gerenciais em PDF, salvando tudo na minha base de dados,

**Para que** eu possa filtrar os melhores fundos (tijolo e papel) com base em critérios objetivos e atualizados, sem precisar consultar múltiplos sites e PDFs manualmente.

---

### Critérios de Aceite (Acceptance Criteria)

**1. Coleta de Dados Estruturados (Diária / Mensal)**

* **Dado** uma lista de tickers de FIIs monitorados (ex.: `BTLG11`, `HGLG11`, `XPML11`, `KNRI11`, `TRXF11`, `MXRF11`),
* **Quando** o job de ingestão diário for executado,
* **Então** o sistema deve consumir APIs gratuitas (como `brapi`, `bolsai` e/ou `OkaneBox`) para atualizar: cotação atual, P/VP, liquidez média diária, *dividend yield* (12m) e valor patrimonial.
* **E** mensalmente, deve baixar e processar os informes públicos da CVM (CSV) para registrar patrimônio líquido, alavancagem (dívida/patrimônio) e resultado contábil/caixa.

**2. Coleta e Extração de Relatórios Gerenciais (PDF)**

* **Dado** que um FII passou pelo filtro quantitativo inicial (patrimônio bilionário e liquidez mínima),
* **Quando** um novo Relatório Gerencial for publicado no Fundos.NET (B3/CVM),
* **Então** o sistema deve baixar o arquivo PDF automaticamente e extrair o texto bruto (`pypdf`/`pdfplumber`).
* **E** deve processar o texto para estruturar em JSON os dados não padronizados:
* **Fundos de Tijolo:** taxa de vacância (física e financeira), quantidade de imóveis/ativos e principais inquilinos (% da receita).
* **Fundos de Papel:** percentual de CRIs *high grade* vs. *high yield*, indexadores (IPCA/CDI) e cobertura dos dividendos pelo resultado recorrente.



**3. Persistência e Rastreabilidade na Base de Dados**

* **Dado** os dados coletados e estruturados nas etapas anteriores,
* **Quando** o processo de salvamento for concluído,
* **Então** a base de dados (PostgreSQL ou Firestore) deve manter o histórico separado em três entidades/coleções: `fiis` (dados mestres), `indicadores_mensais` (série histórica) e `relatorios_gerenciais` (link oficial do PDF, data de publicação, resumo e JSON de qualidade da carteira).
* **E** em caso de falha na API externa ou no *parse* de um PDF, o sistema deve registrar o erro em log e seguir processando os demais fundos sem interromper o job inteiro.

---

### Tarefas Técnicas Sugeridas (Sub-tasks)

* [ ] Modelar as tabelas/coleções (`fiis`, `indicadores_mensais`, `relatorios_gerenciais`) e criar as *migrations* (Alembic) ou regras do Firestore.
* [ ] Implementar o cliente HTTP em Python (`httpx`) para consumo das APIs gratuitas com controle de *rate limit* e *retry*.
* [ ] Criar script de ingestão dos CSVs mensais de FIIs da CVM.
* [ ] Implementar monitor/coletor de PDFs do Fundos.NET + extrator de texto (`pdfplumber`) com saída estruturada (JSON).
* [ ] Agendar a execução dos jobs via *cron* (no servidor Ubuntu) ou GitHub Actions.