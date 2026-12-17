# Ventogildo

App de previsão de vento para **wingfoil**, de um velejador de Brasília. Fala português do Brasil:
responda e escreva tudo (textos do app, commits) em português.

- Site (o que fica na tela de início do iPhone): https://vtgwf67fhk-max.github.io/ventogildo/
  — GitHub Pages da branch `main`, raiz do repositório. Um push na `main` publica em 1–2 min.
- Cópia no Claude: artifact `54126ac3-363a-4212-8bdd-7410a04902e4` (mesmos arquivos). Ao mudar
  `index.html`, `atualizar.py` ou `wrf_meteograma.py`, atualize **os dois**: push no GitHub e
  `publish_files` no artifact (só os arquivos mudados; o artifact guarda o resto).

## Spots

| id | Spot | Cidade CPTEC (id) | Windguru previsão | Medição real |
|---|---|---|---|---|
| `lagoa-formosa` | Lagoa Formosa (GO) | Planaltina GO (2436) | spot 1352197 | estação Windguru 16542 "Pontal da Lagoa" (pico diário) |
| `paranoa` | Paranoá · Concha Acústica (DF) | Brasília (2387) | spot 30317 | INMET A001 (em terra, ~8 km do lago) |

## Como os dados chegam (tudo automático)

O app **não** busca CPTEC nem Windguru sozinho: lê `previsao.json` e `historico.json`.

1. Uma **tarefa agendada** do Claude ("Ventogildo leitura", 5h43 e 11h43 de Brasília) lê num
   navegador o CPTEC multimodelo (API JSON), a tabela do Windguru, a estação 16542 e o INMET,
   monta `entrada.json` e roda `python3 atualizar.py entrada.json historico.json out`.
2. `atualizar.py` também baixa e lê sozinho o **meteograma WRF** do CPTEC (imagem PNG) via
   `wrf_meteograma.py` (precisa de Pillow): mede a linha de vento e as barras de nuvens
   baixas/médias/altas. O CPTEC não publica esses números de outro jeito.
3. A tarefa publica os dois JSON no artifact e dá push deles no GitHub.

Não raspe a API interna do Windguru (pede token); use só o que a página mostra.

## Fontes e o modelo que aprende

- `c` = CPTEC multimodelo ("Multi"), `w` = Windguru ("WG"), `r` = WRF do meteograma.
- `historico.json`: `prev` (pico previsto na véspera por fonte, 9h–18h), `med` (pico medido),
  `ajuste` (fator por fonte), `modelo` (mistura aprendida), `clima` (vento médio por hora da Lagoa).
- `aprender()` em `atualizar.py`: com ≥5 dias completos, testa média simples, pesos por acerto e
  (≥12 dias) regressão ridge sem intercepto; escolhe pela validação deixa-um-de-fora; dias
  recentes pesam mais (meia-vida 20 dias). Resultado em `modelo[spot].coef`.

## Regras do app (index.html)

- Linha **Final** = vento médio (número grande) e rajada (pequeno). Antes de aprender, é a média
  das fontes; depois, `Σ coef × fonte`. Rajada final = final × (rajada/média do Windguru na hora;
  se faltar, da estação; senão 1,4), limitada entre 1,15 e 2.
- Cor segue a Final arredondada: **≥10 nós "Pode ir"** (verde), **7–9 "Arriscado ir"** (amarelo),
  **≤6 "Fique em casa"** (vermelho). "Fique em casa" é só para vento fraco.
- "Pode ir" vira "Arriscado ir" com muitas nuvens baixas/médias (≥50%), chuva provável (≥70%) ou
  rajada final acima do máximo do spot (30 nós).
- Nuvens por altura vêm do WRF; se faltar, do GFS via Open-Meteo (buscado pelo navegador).
  Nuvens baixas/médias atrapalham o vento; céu limpo ou só nuvens altas ajudam.
- Direção mostrada com seta **e** letras (N, NNE, NE, ENE, L, ESE, SE, SSE, S, SSO, SO, OSO, O, ONO, NO, NNO).
- Nada de anotação manual: o usuário quer tudo automático.
- Visual inspirado em Brasília (azul cobalto `#1747a6`, rosa ipê, azulejos, Ponte JK); a
  caricatura do usuário (`caricatura.png`) é o logo e o ícone (`icon-*.png`, `manifest.webmanifest`).

## Testar

`python3 -m http.server 8766` na raiz e abrir com Playwright (tela de 390 px, claro e escuro).
Para testar `atualizar.py` sem navegador: `echo '{}' > e.json`, copie `previsao.json` para
`out/previsao_atual.json` e rode `python3 atualizar.py e.json historico.json out` (ele reaproveita
os dados anteriores e lê o WRF). Não commite os JSON gerados em teste.
