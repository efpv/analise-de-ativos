# Refatoração de Navegação e Posicionamento da Plataforma

## Contexto

A plataforma evoluiu de uma calculadora de preço justo baseada no Método Bazin para uma ferramenta mais completa de análise fundamentalista, contendo:

- Ranking de empresas
- Ranking de bancos
- Indicadores fundamentalistas
- Score proprietário
- Notícias
- Análises individuais
- Screening de ativos

Atualmente existem itens no menu principal que podem estar diluindo a proposta de valor da plataforma:

- Calculadora
- Cash Yield

O objetivo desta tarefa é simplificar a experiência do usuário e fortalecer o posicionamento da marca.

---

## Objetivo Principal

Transformar a plataforma em um screener fundamentalista focado em análise de ativos.

A mensagem principal deve ser:

> Análise Ativos é uma plataforma de análise fundamentalista para investidores de longo prazo.

---

## Alterações de Branding

### Cabeçalho

Substituir:

```text
ANÁLISE DE DIVIDENDOS
Preço Justo Bazin
```

Por:

```text
ANÁLISE FUNDAMENTALISTA
Análise Ativos
```

ou

```text
PLATAFORMA DE ANÁLISE
Análise Ativos
```

Priorizar a primeira opção.

---

## Refatoração do Menu Principal

### Menu Atual

```text
Notícias
Calculadora
Cash-yield
Bancos
Empresas
Como funciona
```

### Novo Menu

```text
Empresas
Bancos
Notícias
Metodologia
```

---

## Página de Metodologia

Criar uma página única contendo:

### Critérios de avaliação

- Score proprietário
- ROE
- P/VP
- Dividend Yield
- CAGR
- Liquidez
- Endividamento

### Fórmulas utilizadas

Documentar:

#### ROE

Lucro Líquido TTM ÷ Patrimônio Líquido mais recente

#### P/VP

Preço atual ÷ Valor Patrimonial por Ação

#### Dividend Yield

Dividendos + JCP dos últimos 12 meses ÷ Preço atual

#### CAGR

Taxa composta de crescimento dos lucros

### Fontes dos dados

- Yahoo Finance
- Demonstrações financeiras públicas
- RSS de notícias

### Limitações

- Dados podem possuir atraso
- Empresas podem revisar balanços
- Indicadores não constituem recomendação de investimento

---

## Refatoração da Calculadora

### Não excluir

A calculadora deve permanecer no sistema.

### Remover do menu principal

Transformar em ferramenta secundária.

Nova localização sugerida:

```text
Empresas > Ferramentas > Preço Justo
```

ou

```text
Empresas > Valuation
```

---

## Refatoração do Cash Yield

### Não excluir

Manter a funcionalidade.

### Remover página independente

O conceito de Cash Yield deve ser incorporado ao screener principal.

---

## Integração com Empresas

Adicionar filtros:

```text
✓ Somente aprovadas
✓ DY mínimo %
✓ ROE mínimo %
✓ P/VP máximo
✓ CAGR mínimo
✓ Cash Yield mínimo
✓ Exibir preço teto Bazin
```

---

## Integração com Tabela de Empresas

Adicionar colunas opcionais:

```text
Preço Teto
Cash Yield
Margem de Segurança
```

Permitir ocultar ou exibir.

---

## Integração com Análise Individual

Na página do ativo:

### Nova seção

```text
Valuation
```

Exibir:

Preço Atual

Preço Teto Bazin

Margem de Segurança

Cash Yield

Status:
✅ Barata
⚠️ Justa
🔴 Cara
```

---

## Experiência Esperada

Após a refatoração o usuário deve enxergar a plataforma como:

- Screener fundamentalista
- Plataforma de análise de empresas
- Ferramenta de pesquisa de ativos

E não apenas como:

- Calculadora Bazin
- Site de dividendos

---

## Resultado Esperado

✅ Navegação mais simples

✅ Marca mais forte

✅ Menos páginas redundantes

✅ Maior foco em Empresas e Bancos

✅ Melhor posicionamento para crescimento futuro

✅ Cash Yield e Preço Justo incorporados como recursos complementares e não como produtos independentes

---

## Critério de Sucesso

Ao entrar no site, um novo usuário deve entender em menos de 10 segundos que:

> A plataforma ajuda a encontrar empresas e bancos de qualidade através de análise fundamentalista, indicadores financeiros e valuation.