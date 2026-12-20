# SPEC de Implementação — Análise e Triagem de FIIs

**Versão:** 1.0
**Data:** 2026-12-19
**Status:** Substituída na interface pelo fluxo de triagem operacional
**Repositório:** `developer/analise-de-ativos`
**Documento de origem:** [`tarefa.md`](tarefa.md)
**Regras locais:** [`AGENTS.md`](../AGENTS.md) e [`../../AGENTS.md`](../../../AGENTS.md)

> Documento histórico da tela antiga de análise de FIIs. A interface foi removida e `/fiis` agora redireciona para `/fiis/triagem`, que usa os snapshots operacionais. Os endpoints desta SPEC permanecem somente por compatibilidade e não são consumidos pela interface atual.

---

## 1. Resumo executivo

Criar a página `/fiis` para comparar FIIs de tijolo e papel com:

- filtros gerais por classe, tamanho, liquidez, vacância, diversificação, alavancagem, P/VP e cobertura de renda;
- filtros específicos de fundos de papel por carteira high grade, concentração e enquadramento tributário;
- tabela comparativa com elegibilidade calculada servidor-side;
- presets salvos e preset ilustrativo `Tijolo com desconto — Ref. 2026`;
- identificação clara de dados ausentes, fontes divergentes e competência dos dados;
- disclaimer permanente de caráter educacional.

---

## 2. Escopo

### 2.1 Entrega

1. Rota HTML `GET /fiis`.
2. Endpoints:
   - `GET /api/v1/fiis/analysis`;
   - `POST /api/v1/fiis/analysis/refresh`;
   - `GET /api/v1/fiis/presets`;
   - `PUT /api/v1/fiis/preferences`.
3. Serviço de normalização e elegibilidade dos FIIs.
4. Snapshot persistido em JSON local e opcionalmente no Firestore.
5. Template `app/templates/fii_analysis.html`.
6. Script estático `app/static/fii-analysis.js`.
7. Estilos aditivos em `app/static/styles.css`.
8. Cache busting do arquivo estático alterado.
9. Testes unitários, API e UI.
10. Atualização da navegação e da documentação pública.

### 2.2 Fora do escopo da v1

- emissão de ordens;
- recomendação individual de compra;
- previsão de renda futura;
- integração automática com corretoras;
- autenticação ou carteira personalizada;
- scraping HTML de múltiplos provedores;
- edição manual dos valores do snapshot pela interface.

### 2.3 Invariantes

1. Contratos existentes não podem ser quebrados.
2. Dados ausentes são exibidos como `N/D` e não são confundidos com zero.
3. Nenhum indicador é estimado quando não estiver disponível na fonte.
4. A interface nunca calcula elegibilidade a partir de dados ocultos ou incompletos.
5. O preset com `BTLG11`, `HGLG11`, `XPML11` e `KNRI11` é somente ilustrativo.
6. O disclaimer educativo é obrigatório na página e no modal/exportação correspondente.
7. Instâncias de serviço em `app/api/routes.py` continuam no nível do módulo para preservar os monkeypatches da suíte.
8. Requisições `GET` não iniciam coleta pesada.

---

## 3. Arquitetura

### 3.1 Camadas

Adicionar os componentes existentes no padrão do repositório:

```text
app/models/fii_analysis.py
app/schemas/fii_analysis.py
app/services/fii_analysis_service.py
app/services/fii_data_provider.py
app/repositories/fii_snapshot_repository.py
app/templates/fii_analysis.html
app/static/fii-analysis.js
app/tests/test_fii_analysis.py
app/tests/test_fii_analysis_api.py
app/tests/test_fii_analysis_ui.js
```

Responsabilidades:

- `models`: entidades imutáveis com dataclasses frozen;
- `schemas`: contratos Pydantic de request/response;
- `services`: normalização, filtros, score de elegibilidade, presets e snapshot;
- `repositories`: leitura/escrita do snapshot local e Firestore;
- `routes`: roteamento HTTP e instância singleton do serviço;
- `templates/js`: apresentação e interação.

### 3.2 Fluxo

1. `POST /api/v1/fiis/analysis/refresh` inicia uma varredura em segundo plano.
2. O provedor coleta ou recebe os dados normalizados.
3. O serviço valida indicadores, datas e origem.
4. O snapshot é substituído somente após sucesso completo da normalização.
5. `GET /api/v1/fiis/analysis` retorna exclusivamente o snapshot existente e filtros aplicados.
6. O frontend realiza polling durante `calculando` e renderiza o resultado em `pronto`.

---

## 4. Modelo de domínio

### 4.1 `FiiAnalysisItem`

Campos obrigatórios:

| Campo | Tipo | Observação |
|---|---|---|
| `ticker` | `str` | Ticker sem sufixo `.SA`. |
| `segment` | enum | `galpoes`, `shoppings`, `lajes`, `hibrido`, `papel`. |
| `p_vp` | `float \| None` | P/VP absoluto. Exemplo: `0.88`. |
| `equity_brl` | `float \| None` | Patrimônio líquido em reais. |
| `avg_daily_volume_brl` | `float \| None` | Média diária negociada em reais. |
| `vacancy_pct` | `float \| None` | Aplicável a fundos de tijolo e híbrido. |
| `tenants_count` | `int \| None` | Quantidade conhecida de inquilinos ou ativos. |
| `leverage_pct` | `float \| None` | Dívida sobre patrimônio líquido. |
| `dividend_coverage_ratio` | `float \| None` | Provento dividido pelo resultado recorrente. |
| `paper_metrics` | objeto | Métricas específicas de fundos de papel. |
| `as_of_date` | `date` | Competência principal do snapshot. |
| `source_notes` | `list[str]` | Origem, data-base e divergências conhecidas. |

Objeto `paper_metrics`:

```python
@dataclass(frozen=True)
class PaperMetrics:
    high_grade_pct: float | None
    max_cri_exposure_pct: float | None
    legacy_cri_cutoff_flag: Literal["ate_2026", "recentes", "misto", "indisponivel"]
```

### 4.2 Metadados de cada métrica

O modelo deve distinguir ausência do valor de ausência da métrica:

| Campo técnico | Uso |
|---|---|
| `value` | Valor normalizado ou `None`. |
| `as_of_date` | Data-base da métrica. |
| `source` | Identificador sanitizado da fonte. |
| `quality` | `disponivel`, `desatualizado`, `divergente`, `indisponivel`. |

Campos ausentes devem carregar `source_notes` e tooltip explícito. Por exemplo: `N/D — métrica não disponível no snapshot de 2026-12-18`.

---

## 5. Filtros

### 5.1 Contrato HTTP

`GET /api/v1/fiis/analysis`

| Parâmetro | Tipo | Default | Validação |
|---|---|---|---|
| `segment` | repetível | vazio | `galpoes`, `shoppings`, `lajes`, `hibrido`, `papel`, `tijolo` |
| `min_equity_brl` | decimal | `None` | `>= 0` |
| `min_avg_daily_volume_brl` | decimal | `None` | `>= 0` |
| `max_vacancy_pct` | decimal | `None` | `0..100` |
| `min_tenants_count` | inteiro | `None` | `>= 0` |
| `leverage` | enum | `todos` | `sem`, `baixa`, `todos` |
| `under_nav_only` | boolean | `false` | P/VP `< 1` |
| `min_dividend_coverage_ratio` | decimal | `None` | `>= 0` |
| `min_high_grade_pct` | decimal | `None` | `0..100` |
| `max_cri_exposure_pct` | decimal | `None` | `0..100` |
| `legacy_cri` | enum | `todos` | `ate_2026`, `misto`, `recentes`, `todos` |
| `preset` | string | `None` | Identificador versionado de preset |

Limites recomendados:

- patrimônio mínimo da UI: `R$ 1 bi`;
- liquidez mínima da UI: definir valor inicialmente como `R$ 500 mil/dia`;
- vacância máxima inicial: `10%`;
- alavancagem baixa inicial: dívida sobre PL `<= 30%`;
- sem alavancagem inicial: dívida sobre PL `<= 5%`.

Os limites podem ser alterados por configuração, mas não podem variar silenciosamente entre API e UI.

### 5.2 Semântica

- filtros de imóvel não descartar um fundo de papel;
- filtros de papel não descartar fundos de tijolo;
- filtro não aplicável é marcado `nao_aplicavel`, não `reprovado`;
- métrica ausente não passa o filtro e recebe motivo explícito;
- para filtro ativo em métrica ausente, o item permanece no resultado e é sinalizado `N/D`;
- “Todos” não impõe restrição;
- `Tijolo` no filtro representa `galpoes`, `shoppings` e `lajes`.

### 5.3 Papel

Os filtros específicos devem considerar somente `paper_metrics`:

| Filtro | Regra |
|---|---|
| high grade mínimo | `high_grade_pct >= mínimo` |
| exposição máxima do devedor | `max_cri_exposure_pct <= máximo` |
| safra | usar `legacy_cri_cutoff_flag` e as regras documentadas |

`legacy_cri_cutoff_flag = ate_2026` exibe CRIs adquiridos até 2026. O sistema deve manter aviso: “Regra tributária sujeita a revisão regulatória”.

---

## 6. Elegibilidade

### 6.1 Grupos de elegibilidade

Quando filtros estiverem ativos, calcular até seis grupos:

1. classe e segmento;
2. tamanho e liquidez;
3. ocupação e diversificação;
4. alavancagem;
5. P/VP;
6. cobertura ou métricas de papel.

Para fundos de tijolo/híbrido, o grupo 6 usa `dividend_coverage_ratio`.
Para fundos de papel, o grupo 3 não é aplicável e o grupo 6 usa `paper_metrics`.

### 6.2 Resultado

Cada item retorna:

```text
flag_elegibilidade = passed / applicable
```

Exemplo:

```json
{
  "eligible": true,
  "eligibility_flag": "5/5",
  "eligibility_details": {
    "segment": "passed",
    "size_liquidity": "passed",
    "vacancy_diversification": "not_applicable",
    "leverage": "passed",
    "p_vp": "passed",
    "paper_metrics": "passed"
  }
}
```

Regras:

- `eligible=true` somente com todos os grupos aplicáveis aprovados;
- métrica ausente gera `failed_missing`;
- filtro não aplicável ao tipo de FII gera `not_applicable`;
- `applicable` só conta regras realmente selecionadas pelo usuário ou preset;
- sem filtros ativos, todos os itens retornam elegibilidade neutra `N/A`, exceto os itens com dados indisponíveis que continuam com avisos.

---

## 7. Preset ilustrativo

Identificador:

```text
tijolo-com-desconto-ref-2026
```

Filtros:

```text
segment=tijolo
under_nav_only=true
max_vacancy_pct=10
leverage=baixa
min_equity_brl=1000000000
min_avg_daily_volume_brl=500000
min_dividend_coverage_ratio=1.0
```

Tickers de referência:

```text
BTLG11, HGLG11, XPML11, KNRI11
```

A UI deve exibir o aviso:

> “Exemplo ilustrativo, não constitui recomendação de compra. Os tickers são usados para demonstrar o preset e não representam recomendação individual.”

Se uma das referências não passar ao filtro:

- permanecer na tabela;
- exibir `N/D` ou razão de reprovação;
- nunca substituí-la silenciosamente por outro ativo.

---

## 8. Persistência de preferências

`PUT /api/v1/fiis/preferences`

O contrato da v1 usa:

```json
{
  "name": "Padrão pessoal",
  "filters": {
    "segment": ["tijolo"],
    "under_nav_only": true,
    "leverage": "baixa"
  }
}
```

Requisitos:

- no máximo cinco combinações por navegador/usuário;
- sem dados pessoais em URL ou logs;
- nome limitado a 80 caracteres;
- frontend usa `localStorage` na v1;
- backend deve aceitar o payload para evoluir a persistência sem quebrar o contrato;
- limpar filtros remove somente filtros ativos e não altera o preset salvo.

---

## 9. Snapshot e atualização

### 9.1 Estados

Endpoint de leitura usa:

```text
vazio | calculando | pronto
```

Campos da resposta:

```text
status, processados, total, atualizado_em, itens, filtros,
disclaimer, avisos, source_health
```

### 9.2 Persistência

- JSON local em `data/fiis_analysis_snapshot.json` ou repositório equivalente;
- Firestore opcional via `STORAGE_BACKEND=firestore`;
- TTL configurável por métrica;
- snapshot inclui versão e data da competência;
- atualização preserva histórico; não apaga snapshots antigos.
- escrita inválida ou corrompida não retorna HTTP 500 com segredo interno.

### 9.3 Divergência de data-base

Quando `p_vp` ou patrimônio vierem de data-base diferente da competência gerencial:

- destacar a linha com badge `Data-base divergente`;
- incluir texto no tooltip e em `source_notes`;
- não ocultar nem alterar o valor.

---

## 10. Interface

### 10.1 Estrutura

1. Topbar com link `FIIs` em todas as páginas existentes.
2. Título `Análise e Triagem de FIIs`.
3. Status de atualização e competência.
4. Aviso do preset ativo.
5. Filtros gerais e seção específica de fundos de papel colapsável.
6. Ações: Aplicar, Limpar, Salvar combinação, Selecionar preset.
7. Tabela comparativa.
8. Disclaimer sempre visível.

### 10.2 Colunas obrigatórias

`Ativos` (ticker e nome), `Valor da cota`, `Patrimônio Líquido`, `P/VP`,
`Dividend Yield`, `Variação 12m`, `Segmento` e `Detalhes`.

O botão `Detalhes` abre a análise completa do fundo: liquidez, vacância,
inquilinos/ativos, alavancagem, cobertura de renda, elegibilidade por filtro,
métricas de crédito e safra tributária quando aplicáveis, além de fontes,
data-base e avisos. Cotação, DY e variação sem fonte no snapshot devem aparecer
como `N/D`, sem estimativa.

### 10.3 Interação

- ordenação por P/VP deve colocar maiores descontos primeiro;
- ordenar pelas colunas numéricas por valor crescente ou decrescente;
- filtro ausente permanece filtrável na UI, mas deve mostrar tooltip do motivo;
- valores monetários usam locale `pt-BR`;
- percentuais usam vírgula como separador decimal;
- `N/D` é reservado para ausência real, não para zero;
- dados de terceiros usam `textContent`, nunca `innerHTML`.

### 10.4 Estados

- `vazio`: snapshot inexistente ou inválido;
- `calculando`: progresso e polling a cada 3 segundos;
- `pronto`: tabela completa;
- `erro`: mensagem sanitizada sem URL, token ou payload externo;
- `sem_resultados`: filtros ativos sem correspondências.

---

## 11. Segurança e observabilidade

- nunca incluir API keys, tokens ou URLs autenticadas em logs ou respostas;
- preservar identificadores sanitizados em logs: ticker, status HTTP, fonte e competência;
- capturar exceções específicas do provedor;
- não usar `except Exception: pass`;
- timeout obrigatório para provedores externos;
- não registrar dados pessoais ou combinações completas de filtros em logs;
- usar `asyncio.to_thread` ou worker para I/O bloqueante em rotas assíncronas.

---

## 12. Testes

Cobertura mínima:

1. filtro por cada segmento;
2. filtro `tijolo` incluindo galpões, shoppings e lajes;
3. P/VP abaixo de 1 e ordenação por maior desconto;
4. dados ausentes exibidos como `N/D`;
5. métrica ausente não passa filtro ativo;
6. métrica não aplicável não reprova;
7. fundo de papel com carteira high grade;
8. concentração máxima do devedor;
9. filtro tributário `até 2026`;
10. divergência de data-base;
11. preset retorna os quatro tickers sem recomendação;
12. cálculo da flag `passed/applicable`;
13. salvar, aplicar, limpar e sobrescrever preferências;
14. snapshot vazio, calculando e pronto;
15. cache corrompido ou formato inválido;
16. refresh concorrente não inicia duas varreduras;
17. resposta 400/422 para filtros inválidos;
18. disclaimer visível na página;
19. cache busting após alteração de CSS/JS.

Comandos relevantes:

```bash
python -m pytest app/tests/test_fii_analysis.py app/tests/test_fii_analysis_api.py
node --test app/tests/test_fii_analysis_ui.js
```

---

## 13. Checklist de implementação

- [ ] criar modelos e schemas;
- [ ] criar repositório de snapshot;
- [ ] criar serviço de filtros e elegibilidade;
- [ ] adicionar endpoints;
- [ ] adicionar página e navegação;
- [ ] adicionar filtros gerais e filtros de papel;
- [ ] adicionar preset ilustrativo;
- [ ] adicionar persistência local de preferências;
- [ ] adicionar estados vazio/calculando/pronto/erro;
- [ ] adicionar aviso regulatório e disclaimer;
- [ ] atualizar `styles.css?v=` no template;
- [ ] escrever testes Python e Node;
- [ ] executar os testes relevantes;
- [ ] revisar `git status --short --branch`;
- [ ] confirmar ausência de secrets e arquivos temporários.
