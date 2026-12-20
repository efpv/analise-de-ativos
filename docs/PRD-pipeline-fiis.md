# PRD — Pipeline de Dados de FIIs

**Versão:** 1.0  
**Data:** 2026-12-19  
**Status:** Proposto para implementação  
**Owner:** Produto / Engenharia de Dados  
**Pedido original:** [`docs/tarefa.md`](../tarefa.md)  
**Documento relacionado:** [`docs/spec_triagem_e_alertas_de_fiis.md`](spec_triagem_e_alertas_de_fiis.md)

> Este PRD define o problema, o valor esperado e os critérios de aceite. A especificação técnica futura definirá módulos, contratos e detalhes de implantação. Este documento não assume que uma API de terceiros tenha disponibilidade, estabilidade ou gratuidade permanente.

---

## 1. Sumário executivo

O produto precisa de uma base histórica própria para FIIs, semelhante ao pipeline de mercado já existente para ações. A base combinará:

1. **Dados regulatórios estruturados**, priorizando arquivos e informes públicos da CVM.
2. **Relatórios gerenciais publicados pelos administradores**, descobertos em fontes oficiais, como Fundos.NET/B3 ou a página de relações com investidores do próprio fundo.
3. **Dados de mercado**, obtidos por adaptadores para provedores gratuitos candidatos, como BRAPI, Yahoo Finance, Bolsaí ou OkaneBox, somente quando o campo e as condições de uso forem adequados.

Um operador inicia a atualização manualmente por um botão na tela **Gerar Lista** (`/gerarlista`). A execução atualiza cadastro e indicadores, detecta novos documentos, extrai informações dos PDFs e persiste os resultados com origem e evidência. Não haverá agendamento automático nesta fase. A base servirá primeiro para consulta e triagem; não emitirá recomendações de compra ou venda.

---

## 2. Contexto e problema

Hoje a aplicação não mantém uma base de FIIs equivalente à base de cotações e proventos de ações. Informações importantes estão dispersas entre arquivos da CVM, dados de mercado e relatórios mensais em PDF. Isso torna a análise manual, difícil de repetir e sujeita a divergências sem rastreabilidade.

O projeto já prevê indicadores de qualidade e risco, como alavancagem, cobertura de rendimentos, vacância, concentração de inquilinos e composição de CRIs. Para calculá-los ao longo do tempo, precisamos registrar os valores reportados, o período de referência e a fonte de cada campo.

### 2.1 Princípios de produto

- Priorizar fonte oficial do regulador, da bolsa ou do administrador do fundo.
- Tratar provedores gratuitos de mercado como dependências substituíveis, não como fonte de verdade regulatória.
- Guardar dados ausentes como ausentes; não estimar nem completar por inferência.
- Manter cada valor rastreável ao documento, página e trecho de origem quando extraído de PDF.
- Isolar falhas por provedor, fundo e documento; uma falha parcial não cancela o lote.
- Usar a infraestrutura de persistência já adotada pelo projeto sempre que viável.

---

## 3. Objetivos e métricas de sucesso

### 3.1 Objetivos

| ID | Objetivo | Medição |
|---|---|---|
| O1 | Construir um histórico próprio e reproduzível de FIIs | Indicadores e documentos persistidos por ticker e competência |
| O2 | Reduzir a coleta manual de relatórios | Novos relatórios oficiais detectados e processados ao iniciar uma atualização pela tela |
| O3 | Tornar os dados auditáveis | Todo campo extraído tem fonte; campos de PDF têm página e evidência |
| O4 | Permitir evolução da triagem de risco | Dados necessários ao PRD de triagem disponíveis ou explicitamente ausentes |
| O5 | Operar sem dependência obrigatória de serviço pago | Nenhum provedor pago necessário para o pipeline básico |
| O6 | Conter falhas e custos | Execução continua após falha individual; limites e cotas de cada fonte são observáveis |

### 3.2 Metas para o piloto

| Métrica | Meta |
|---|---:|
| Fundos do piloto processados | 6 de 6, com resultado explícito por fundo |
| Relatórios gerenciais recentes identificados | Pelo menos 1 por fundo, quando publicado e acessível |
| Indicadores extraídos sem evidência | 0 |
| Falha de um fundo que interrompe o lote | 0 |
| Registros duplicados após reexecução | 0 |
| Campos sem valor reportado apresentados como zero | 0 |

O piloto usa os exemplos da tarefa: `BTLG11`, `HGLG11`, `XPML11`, `KNRI11`, `TRXF11` e `MXRF11`. A meta de relatório não implica que todos os fundos publiquem documentos no mesmo calendário.

---

## 4. Público-alvo

| Persona | Necessidade |
|---|---|
| Investidor usuário da aplicação | Consultar informações comparáveis com data e fonte claras |
| Desenvolvedor | Consumir um contrato estável, sem acoplar a API a cada fornecedor |
| Operador do pipeline | Executar carga inicial e incremental e entender falhas parciais |
| Analista de dados | Conferir o valor extraído contra o documento original |

---

## 5. Escopo

### 5.1 Dentro do escopo da v1

- Construir e atualizar universo de FIIs a partir de cadastro público da CVM.
- Fazer carga inicial do piloto e atualizações incrementais.
- Coletar dados de mercado disponíveis por adaptadores de provedores gratuitos qualificados.
- Baixar ou registrar relatórios gerenciais públicos de fontes oficiais.
- Extrair texto de PDFs digitais; classificar documentos e campos por categoria de fundo.
- Persistir cadastro, séries mensais, documentos, status de processamento, origem e evidências.
- Disponibilizar dados para leitura pela aplicação, sem chamada ao provedor externo no caminho de leitura.
- Registrar falhas por fonte/fundo/documento e continuar o processamento.
- Iniciar atualização manual pela tela **Gerar Lista** (`/gerarlista`), com progresso e resultado visíveis ao operador.
- Executar localmente para desenvolvimento e validação.

### 5.2 Fora do escopo da v1

- Recomendações automáticas de compra, venda ou alocação.
- Garantia de cobertura de todos os campos em todos os fundos.
- Extração sem revisão de documentos escaneados ou tabelas complexas por OCR.
- Uso obrigatório de LLM ou serviço externo pago para interpretar PDFs.
- Scraping autenticado, contorno de CAPTCHA, paywall ou restrições técnicas/contratuais.
- Substituir ou reescrever o pipeline existente de ações.
- Construir uma interface completa de triagem de FIIs. O pipeline deve fornecer os dados para essa evolução.
- Parsing de comunicados que não sejam necessários aos indicadores definidos para v1.

---

## 6. Fontes de dados e política de uso

### 6.1 Hierarquia por tipo de dado

| Tipo de dado | Fonte preferencial | Alternativa | Regra |
|---|---|---|---|
| Cadastro, situação e identificação do fundo | Cadastro/dados abertos da CVM | Catálogo local derivado e versionado | CVM é referência para identidade regulatória |
| Informes periódicos e dados contábeis estruturados | Arquivos públicos e informes da CVM | Relatório oficial do administrador | Guardar competência e nome do informe |
| Relatório gerencial e composição da carteira | Fundos.NET/B3 ou página oficial do administrador | Outra página oficial do próprio fundo | Guardar URL oficial, publicação e hash do arquivo |
| Preço, volume, P/VP e DY de mercado | Provedor gratuito qualificado por campo | Outro adaptador qualificado | Expor provedor, horário de coleta e avisos |
| Proventos/rendimentos | Informe/evento oficial disponível; provedor de mercado como conferência | Provedor alternativo | Não misturar valores sem registrar origem e metodologia |

Os fornecedores citados na tarefa — BRAPI, Yahoo Finance, Bolsaí e OkaneBox — são **candidatos a avaliação**, não dependências garantidas. Antes de habilitar qualquer adaptador, confirmar cobertura de FIIs, limites, autenticação, termos de uso, atribuição exigida, estabilidade do formato e possibilidade de uso automatizado. Dados de fontes distintas não devem ser fundidos silenciosamente.

### 6.2 Qualificação de cada fonte

Antes do uso em produção, registrar por provedor:

- campos cobertos e amostra de tickers testada;
- frequência e defasagem observadas;
- limites de requisição, autenticação e política de retentativa;
- termos de uso, atribuição e restrições de armazenamento;
- taxa de campos ausentes e divergência observada contra fonte oficial;
- comportamento quando o serviço está indisponível.

O pipeline deve continuar útil sem qualquer API comercial de mercado: falhas nesses adaptadores deixam os campos de mercado ausentes e geram aviso, sem impedir a ingestão dos documentos da CVM ou dos administradores.

### 6.3 Descoberta de relatórios

- Consultar fontes públicas oficiais somente quando o operador iniciar uma atualização e dentro dos limites e termos publicados.
- Quando não houver feed ou interface estável, usar apenas páginas públicas acessíveis e permitidas; não presumir endpoint privado.
- Adotar intervalo configurável, cache, identificação de documento já visto e limite de downloads por execução.
- Não republicar o PDF. Guardar o link para a fonte oficial e metadados necessários à auditoria.
- Se a descoberta automática não for confiável para um administrador, permitir uma lista de URLs oficiais configurada para aquele fundo, mantendo a mesma trilha de auditoria.

---

## 7. Dados e modelo conceitual

A implementação deverá persistir, no mínimo, três conjuntos lógicos:

### 7.1 `fiis` — cadastro mestre

- ticker, nome e identificadores regulatórios disponíveis;
- administrador/gestor, classe ou segmento quando informado;
- situação, data da última verificação e fonte;
- categoria normalizada (`tijolo`, `papel`, `hibrido`, `outro` ou `desconhecido`), com origem e possibilidade de correção.

### 7.2 `indicadores_mensais` — série histórica

Chave lógica: ticker + competência + provedor/fonte quando necessário para evitar sobrescrever dados conflitantes.

Campos que podem ser coletados quando publicados:

- preço, valor patrimonial por cota, P/VP, liquidez média e DY, com janela/metodologia;
- patrimônio líquido, valor de mercado, ativo total, passivo total e obrigações;
- rendimentos distribuídos, resultado contábil e resultado caixa/recorrente por cota;
- reserva acumulada por cota;
- vacância física e financeira;
- quantidade de imóveis/ativos, inquilinos e concentração de receita;
- percentual de contratos atípicos e WALE;
- exposição a CRIs por indexador e classificação de risco, quando o relatório informar;
- indicadores derivados definidos em especificação técnica posterior.

Cada campo deve distinguir `valor`, `unidade`, `competencia`, `fonte`, `coletado_em`, `metodologia` e, se derivado, os campos de entrada. Valor desconhecido permanece nulo; não usar zero como substituto.

### 7.3 `relatorios_gerenciais` — documentos e extrações

- ticker, competência, data de publicação e tipo de documento;
- URL oficial, nome, formato, tamanho e SHA-256;
- data de descoberta/download e status de processamento;
- resumo informativo, sem recomendação;
- campos extraídos em estrutura JSON;
- por campo: valor, unidade, página, trecho de evidência, método de extração, confiança e estado de validação;
- erro sanitizado quando download ou parsing falhar.

O documento original continua hospedado pela fonte oficial. O sistema guarda metadados e evidências mínimas, respeitando termos e direitos de uso.

### 7.4 Evidência e confiança

- Extração de texto digital: cada dado numérico precisa apontar à página e trecho de texto de onde veio.
- Campo não encontrado ou ambíguo: `null` e estado `revisao_necessaria`; não completar por contexto.
- Baixa confiança, conflito entre documento e API, ou mudança brusca: sinalizar para revisão, sem ocultar o valor bruto reportado.
- Preservar separadamente o valor como reportado e o valor normalizado; não sobrescrever a origem.

---

## 8. Requisitos funcionais

Prioridade: **P0** bloqueante para piloto; **P1** necessário para primeira operação ampla; **P2** evolução.

| ID | Requisito | Prioridade |
|---|---|---|
| RF-01 | Criar universo de FIIs a partir de fonte pública da CVM e manter origem e data da atualização. | P0 |
| RF-02 | Permitir piloto por lista explícita de tickers e expansão para universo configurado. | P0 |
| RF-03 | Coletar dados de mercado por adaptadores independentes; cada campo registra provedor e horário. | P0 |
| RF-04 | Qualificar cobertura/termos de cada API antes de ativá-la; falha de uma API não bloqueia outras fontes. | P0 |
| RF-05 | Descobrir relatórios gerenciais públicos e reconhecer documentos já processados por URL/hash. | P0 |
| RF-06 | Extrair texto de PDF digital e identificar ticker, competência e campos reconhecidos. | P0 |
| RF-07 | Separar extração de fundos de tijolo e papel, sem exigir que um modelo sirva para ambos. | P0 |
| RF-08 | Persistir referência oficial, metadados, status, evidência por campo e erros parciais. | P0 |
| RF-09 | Não converter ausência em zero, não inferir valor não publicado e não misturar fontes sem indicar origem. | P0 |
| RF-10 | Reexecutar carga sem criar duplicatas nem sobrescrever silenciosamente um valor divergente. | P0 |
| RF-11 | Isolar erro por fonte, ticker e PDF; a execução deve processar os demais itens. | P0 |
| RF-12 | Oferecer modo de simulação/validação sem persistência antes da carga real. | P1 |
| RF-13 | Permitir consulta da série mensal, dos relatórios e dos avisos pela aplicação. | P1 |
| RF-14 | Permitir configuração de universo, limites, fontes e período de carga sem alterar lógica de domínio. | P1 |
| RF-15 | Manter relatório operacional com contagem de encontrados, novos, processados, ignorados e falhos. | P1 |
| RF-16 | Oferecer na tela **Gerar Lista** ação manual para iniciar a atualização e exibir progresso, horário da última execução e resultado. | P0 |
| RF-17 | Impedir início duplicado enquanto houver execução ativa e restringir o acionamento a operador autorizado. | P0 |
| RF-18 | Retornar o controle à interface sem manter a requisição HTTP aberta durante a ingestão; permitir consultar o estado da execução. | P0 |

### 8.1 Campos-alvo por tipo de fundo

| Categoria | Campos prioritários extraídos de relatório |
|---|---|
| Tijolo | Vacância física/financeira; quantidade de imóveis; principais inquilinos e participação na receita; contratos típicos/atípicos; WALE quando disponível |
| Papel | Composição da carteira de CRIs; indexadores IPCA/CDI e percentuais; classificação de risco quando explicitamente reportada; resultado recorrente/caixa; rendimentos e cobertura |
| Híbrido/desconhecido | Aplicar apenas campos identificáveis e marcá-los como não aplicáveis ou não reportados quando apropriado; nunca presumir categoria pelo ticker |

“High grade” e “high yield” só podem ser armazenados como classificação do próprio administrador ou de uma metodologia explicitamente documentada. Não inferir rating a partir do nome do devedor ou do indexador.

---

## 9. Requisitos não funcionais

| ID | Categoria | Requisito |
|---|---|---|
| RNF-01 | Custo | Nenhum serviço pago é requisito para ingestão básica. Free tier e cotas devem ser verificados no momento do deploy; não prometer custo zero. |
| RNF-02 | Resiliência | Timeout, retentativa com backoff e limites por fonte; respeitar `Retry-After` quando fornecido. |
| RNF-03 | Integridade | Escritas idempotentes, competências explícitas e nenhuma substituição silenciosa de dado conflitante. |
| RNF-04 | Segurança | Sem credenciais em código, logs, URLs públicas ou mensagens de erro. |
| RNF-05 | Privacidade/direitos | Coletar apenas informação pública e respeitar termos, limites técnicos e direitos dos documentos. |
| RNF-06 | Observabilidade | Log estruturado com execução, ticker, fonte, etapa, resultado e duração, sem corpo bruto ou segredo. |
| RNF-07 | Manutenibilidade | Adaptadores isolados por provedor; alteração de fornecedor não altera o modelo de domínio. |
| RNF-08 | Qualidade | Todo dado extraído de documento tem proveniência e estado de validação. |
| RNF-09 | Disponibilidade | Consulta da base persistida não deve depender de chamada síncrona ao provedor externo. |
| RNF-10 | Operação | Execução iniciada pela interface com limites de duração e tamanho de lote; falha parcial deve aparecer no resumo. |

---

## 10. Atualização manual e fluxo operacional

1. Operador autorizado abre **Gerar Lista** (`/gerarlista`) e aciona **Atualizar base de FIIs**.
2. A interface inicia uma execução incremental; a carga inicial pode usar a mesma ação com opção explícita de carga completa.
3. A tela informa que a execução começou, mostra progresso por etapa/fundo e permite consultar o resultado sem manter a página aberta.
4. O processamento atualiza cadastro, busca dados de mercado nos provedores habilitados, descobre documentos e baixa apenas relatórios novos.
5. O sistema extrai texto e dados, registra evidências e marca itens que precisam de revisão.
6. O sistema persiste os resultados e apresenta contagens de encontrados, novos, processados, ignorados e falhos.

Não haverá Cloud Scheduler, cron ou atualização automática na v1. O operador decide quando atualizar. Cada clique deve respeitar rate limits, cache, deduplicação e limites por execução; uma execução em andamento bloqueia um novo acionamento.

O processamento deve ocorrer de forma assíncrona em relação à requisição da interface. A tela deve permitir retomar a consulta do estado após recarregar ou reabrir a página. O mecanismo de execução não deve depender de agendamento automático.

---

## 11. Critérios de aceite

### 11.1 Piloto

1. Executar para `BTLG11`, `HGLG11`, `XPML11`, `KNRI11`, `TRXF11` e `MXRF11`.
2. Registrar cadastro e dados disponíveis com fonte e data, sem falhar quando um provedor não cobrir um ticker.
3. Encontrar e registrar ao menos o relatório gerencial mais recente publicamente disponível de cada fundo; se não localizado, registrar a tentativa e o motivo.
4. Extrair texto de PDF digital e gravar extrações reconhecidas com referência de página e evidência.
5. Para fundos de tijolo, testar vacância e composição/inquilinos quando reportados.
6. Para fundos de papel, testar composição/indexadores de CRIs e resultado/rendimento quando reportados.
7. Campos ausentes ou ambíguos devem continuar nulos e marcados; não gerar valor inventado.
8. Reprocessar a mesma execução sem duplicar documentos ou séries.
9. Simular timeout de API, erro HTTP, PDF inválido e campo ambíguo; os demais tickers/documentos continuam.
10. Uma pessoa deve conseguir conferir cada campo extraído contra o PDF oficial pelo link, página e trecho.

### 11.2 Primeira versão operacional

- Carga inicial e incremental reproduzíveis por acionamento manual na tela e em ambiente local.
- A ação da tela é restrita a operador autorizado, evita execuções simultâneas e não mantém a requisição aberta até o fim do processamento.
- Progresso e resultado permanecem consultáveis após recarregar a página.
- Não existe job agendado nem execução automática na v1.
- Configuração e documentação de fonte, cotas, armazenamento, permissões e operação manual.
- Consulta dos dados persistidos sem chamadas a fontes externas no caminho de leitura.
- Resumo da execução diferencia sucesso, sucesso parcial e erro de configuração.
- Nenhum segredo, conteúdo de resposta completo ou URL autenticada aparece nos logs.

---

## 12. Plano de entrega

| Fase | Entrega | Saída para avançar |
|---|---|---|
| F0 — Qualificação de fontes | Matriz de APIs candidatas e fontes oficiais; amostras e termos revisados | Campos e fontes viáveis documentados, sem dependência não validada |
| F1 — Cadastro e mercado | Universo CVM, adaptadores qualificados, armazenamento e carga piloto | Dados repetíveis e rastreáveis para os seis FIIs |
| F2 — Documentos | Descoberta, deduplicação, download e extração de PDF digital | Relatórios com texto e extrações evidenciadas |
| F3 — Qualidade e operação | Revisão de extrações ambíguas, atualização incremental manual pela interface, monitoramento e instruções de operação | Critérios de aceite operacional atendidos |
| F4 — Triagem | Consumo da base pela API e interface de triagem | Métricas do PRD de triagem calculadas com dados persistidos |

F0 é obrigatória: confirmar URLs/formato atuais da CVM e Fundos.NET, cobertura real dos provedores e permissões de coleta antes de comprometer a implementação com endpoints específicos.

---

## 13. Riscos e mitigação

| Risco | Impacto | Mitigação |
|---|---|---|
| API gratuita muda, limita ou deixa de oferecer FIIs | Campos de mercado incompletos | Adaptadores substituíveis, cache, fonte oficial prioritária e aviso de dado ausente |
| Portal altera HTML, autenticação ou formato de documentos | Falha de descoberta/download | Detector monitorado, fontes oficiais alternativas e lista de URLs administrável |
| PDF muda layout ou contém tabelas difíceis | Erro/omissão em extração | Evidência por campo, nulos explícitos, estado de revisão e testes por documento |
| Número extraído incorretamente parece válido | Decisão baseada em dado errado | Não confiar só em regex; validação de unidade/faixa, evidência e revisão de baixa confiança |
| Relatórios usam conceitos não comparáveis | Comparação enganosa | Guardar definição/metodologia reportada e evitar normalização sem regra documentada |
| Frequência de coleta causa bloqueio | Interrupção do job ou violação de termos | Rate limit configurável, baixa concorrência, cache e respeito a políticas da fonte |
| Armazenamento/custo excede expectativa | Custo operacional | Guardar link, hash e extrações necessárias; revisar cotas e custos antes de escalar |

---

## 14. Decisões pendentes para a especificação técnica

1. Validar o mecanismo público de descoberta/download de informes da CVM e relatórios do Fundos.NET/B3.
2. Qualificar quais provedores gratuitos realmente cobrem preço, P/VP, liquidez e DY para os seis tickers.
3. Definir o período de carga histórica inicial além do relatório mais recente.
4. Definir se PDFs e texto extraído ficam apenas como metadados/evidências ou se o texto completo será armazenado.
5. Definir limiar de confiança e quais campos exigem validação humana antes de aparecerem na triagem.
6. Alinhar o modelo mensal deste pipeline com a coleção `fii_snapshots` prevista na especificação de triagem, evitando duas fontes de verdade.
7. Confirmar cotas e custo atuais do Firestore, execução assíncrona e armazenamento de documentos no ambiente alvo.

---

## 15. Referências

- Pedido de produto: [`docs/tarefa.md`](../tarefa.md)
- Triagem e alertas de risco: [`docs/spec_triagem_e_alertas_de_fiis.md`](spec_triagem_e_alertas_de_fiis.md)
- PRD do pipeline de ações: [`docs/PRD-pipeline-mercado.md`](PRD-pipeline-mercado.md)
- Especificação técnica do pipeline de ações: [`docs/especificacao-tecnica-pipeline-mercado.md`](especificacao-tecnica-pipeline-mercado.md)
- Configuração de persistência atual: [`docs/configuracao-firestore.md`](configuracao-firestore.md)
