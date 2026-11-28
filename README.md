# Robô de RPV — PJe (MNI)

Robô em Python que lê a lista de processos de um PDF, consulta em massa o PJe do TJPI pelo webservice oficial (MNI/SOAP), encontra os ofícios de RPV e precatório escondidos entre os documentos e entrega uma planilha conferida com quanto foi requisitado em cada processo.

> Versão de portfólio de um sistema desenvolvido para um escritório de advocacia. Todos os dados, nomes e números aqui são fictícios.

## O problema

O escritório precisava saber, em mais de mil e quinhentos processos contra a Fazenda Pública, em quais já tinha saído RPV (requisição de pequeno valor) ou precatório, e de quanto. No PJe do TJPI os cartórios quase nunca usam o tipo de documento "Ofício Requisitório": lançam a RPV como **"Ofício"** genérico, junto com centenas de outros ofícios. Fazer isso à mão é abrir processo por processo, documento por documento, e copiar valores para uma planilha.

## A solução

- **Lista de processos a partir de PDF**: extrai os números CNJ do relatório exportado do software jurídico (tolera os espaços que a extração de PDF insere, tira repetições, identifica o tribunal pelo segmento `J.TR`). Também aceita `.xlsx` e `.txt`.
- **Cliente MNI 2.2.2 (SOAP)** escrito do zero sobre `requests`: lista documentos e movimentos, baixa documentos um a um (o MNI do TJPI entrega 1 por chamada), entende respostas MTOM/XOP, separa login recusado de processo sem acesso, e busca processos derivados no 2º grau.
- **Detector de ofício requisitório**: abre todo documento do tipo "Ofício", os tipos próprios de RPV/precatório e os documentos ligados ao movimento "Expedição de RPV/Precatório"; só guarda o que é ofício **expedido pelo juízo** (petições de advogado pedindo a RPV ficam de fora).
- **Extração dos campos** de três modelos de ofício (formulário do PJe, SEI e SAPRe): nº do ofício, valor bruto, credor e CPF, honorários contratuais e de sucumbência, devedor, data-base. Lê valores mal digitados ("1.813 , 13", "5,347,97") e **valores por extenso**.
- **Conferência automática (C1–C6)** de cada ofício: o valor bruto fecha com as parcelas, o número bate com o extenso, o total aparece escrito, campos obrigatórios, espécie coerente (e aviso de RPV acima do teto legal) e mesmo credor com outro valor no processo.
- **Humano no circuito**: o que não passa nas checagens vai para conferência manual; a decisão (total, se conta, justificativa e trecho do documento) fica num JSON e é aplicada por cima do automático.
- **Reexpedições e cópias não somam duas vezes**: mesmo credor e mesmo valor em ofício posterior vira "reexpedição"; ofício que diz "retifica/substitui" desativa o anterior.
- **Ordens sem ofício**: acha decisões que mandaram expedir RPV/precatório e ainda não têm ofício no PJe (dinheiro determinado, mas parado).
- **Planilha final** (openpyxl, sem fórmulas): Resumo, Por processo, RPVs, Conferência (com coluna para o escritório validar) e Determinadas, sem ofício.
- **Modo de demonstração**: roda o mesmo código com respostas do MNI gravadas e fictícias, sem login nem acesso ao PJe.

## Arquitetura

```mermaid
flowchart LR
    PDF[PDF com a lista<br/>de processos] --> X[extrair_processos.py<br/>números CNJ + tribunal]
    X --> B[baixar_rpv.py<br/>3 consultas em paralelo]
    B <-->|SOAP consultarProcesso<br/>1 documento por chamada| MNI[(PJe TJPI<br/>MNI 2.2.2)]
    B --> L[leitura.py<br/>é ofício requisitório?<br/>extrai os campos]
    L --> DB[(SQLite<br/>estado retomável)]
    DB --> C[conferir.py<br/>checagens C1-C6]
    H[decisões manuais<br/>JSON] --> C
    DB --> O[ordens.py<br/>expedição determinada<br/>e sem ofício]
    H --> O
    C --> R[relatorio.py]
    O --> R
    R --> XLSX[RPV_resultado.xlsx]
```

Decisões técnicas importantes:

- **Respeito ao tribunal.** Um limitador de velocidade compartilhado entre as threads espaça as chamadas; a cada HTTP 429 a velocidade cai 40% e todos esperam; depois de muitas chamadas aceitas ela sobe 10%, até o teto. Erros 5xx e de rede são repetidos com espera crescente.
- **Proteção da senha do advogado.** A senha nunca vai para arquivo (variável de ambiente, Gerenciador de Credenciais do Windows ou pergunta no terminal). Se o login é recusado no primeiro processo, ou 3 vezes seguidas, o robô para sozinho para não bloquear o acesso.
- **Retomável e idempotente.** O estado fica num SQLite; pode parar com Ctrl+C e continuar de onde parou. `--refazer` consulta de novo para pegar RPVs novas.
- **Sinal duplo para achar a RPV.** O movimento "Expedição de RPV" aponta para o ofício, mas sozinho acha só parte delas (muitas vêm como "Expedição de Ofício" genérico). Por isso o robô abre todo "Ofício" e usa o movimento como fonte extra.
- **Conferência antes de somar.** Nenhum valor entra no total sem passar pelas checagens ou por uma decisão humana registrada com justificativa e trecho do documento.
- **Demonstração sem mocks no meio do código.** O modo demo troca só a camada de rede (`mni_gravado.py`): o envelope SOAP montado pelo cliente real é lido para escolher a resposta gravada, e todo o resto (XML, base64, PDF, erros) é o código de produção.

## Stack

- **Python 3.10+**
- **requests** (SOAP/MNI feito à mão, com `xml.etree`), **pypdf** (texto de PDF), **openpyxl** (planilha)
- **SQLite** (estado), **ThreadPoolExecutor** (consultas em paralelo)
- **pytest**
- API pública do **DataJud** (CNJ) para a triagem por fase processual

## Como rodar

### Demonstração (sem acesso ao PJe)

```bash
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python demo.py
```

A demonstração lê `exemplos/processos_exemplo.pdf` (8 processos fictícios), "consulta" o MNI com as respostas gravadas em `exemplos/mni/`, confere os ofícios e gera `demo_saida/RPV_resultado_demo.xlsx`. O cenário cobre: RPV lançada como "Ofício" genérico, precatório em PDF, reexpedição que não pode somar duas vezes, petição de advogado que não é ofício, ofício que não é requisitório, ordem de expedição sem ofício, valor bruto digitado errado resolvido por decisão manual, processo não encontrado e processo de outro tribunal. Os dados da demonstração são gerados por `exemplos/gerar_exemplos.py`.

### Uso real

```bash
copy config.exemplo.ini config.ini       # Linux/macOS: cp
# em config.ini: aponte [arquivos] processos para o PDF da lista; o CPF pode ir em PJE_CPF
python extrair_processos.py processos.pdf          # confere os números achados no PDF
python baixar_rpv.py --teste 0800101-00.2021.8.18.0001   # testa o login com 1 processo
python triagem_datajud.py                          # fase de cada processo pelo DataJud (exige DATAJUD_CHAVE)
python baixar_rpv.py --so-cumprimento              # primeiro os que estão em cumprimento de sentença
python baixar_rpv.py --com-transito                # depois os que têm trânsito em julgado
#   (sem a triagem, rode só  python baixar_rpv.py  para varrer todos)
python conferir.py                                 # checagens C1-C6 + decisões manuais
python ordens.py coletar && python ordens.py resumo
python relatorio.py                                # gera saida/RPV_resultado.xlsx
```

Variáveis de ambiente: `PJE_CPF` e `PJE_SENHA` (opcionais; sem elas o programa pergunta) e `DATAJUD_CHAVE` (chave **pública** do DataJud, publicada pelo CNJ em <https://datajud-wiki.cnj.jus.br/api-publica/acesso/>).

## Testes

```bash
python -m pytest
```

Cobrem a extração de números do PDF, a leitura de valores (inclusive por extenso), o detector de ofício, o cliente MNI (envelope, base64, MTOM, login recusado, processo sem acesso), as checagens de conferência e a demonstração inteira de ponta a ponta.

## Resultados

Na execução real, para um escritório:

- **1.534 processos** analisados no PJe do TJPI;
- cerca de **R$ 1,9 milhão em RPVs expedidas** identificadas e conferidas;
- **R$ 486 mil determinados pelo juiz e ainda sem ofício** no PJe, que viraram lista de cobrança.

Na versão de produção havia também módulos fora deste repositório: download dos autos completos em lotes, OCR de autos físicos digitalizados e uma segunda leitura independente dos ofícios para validar a primeira.

## Autor

**Carlos Eduardo Brandão Benedito**: [github.com/cadubra2](https://github.com/cadubra2)

## Licença

[MIT](LICENSE)
