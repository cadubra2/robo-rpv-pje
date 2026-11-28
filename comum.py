"""Funções compartilhadas: configuração, lista de processos, cliente do MNI e banco de estado."""
import configparser
import os
import re
import sqlite3

PASTA = os.path.dirname(os.path.abspath(__file__))


def arquivo_config():
    """config.ini (uso real) ou o arquivo apontado por RPV_CONFIG (ex.: config.demo.ini)."""
    nome = os.environ.get("RPV_CONFIG") or "config.ini"
    return nome if os.path.isabs(nome) else os.path.join(PASTA, nome)


def config():
    arq = arquivo_config()
    if not os.path.exists(arq):
        raise SystemExit(f"Configuração não encontrada: {arq}\n"
                         "Copie config.exemplo.ini para config.ini, ou rode a demonstração:  python demo.py")
    c = configparser.ConfigParser(inline_comment_prefixes=(";",))
    c.read(arq, encoding="utf-8")
    return c


def caminho(cfg, chave):
    return os.path.normpath(os.path.join(PASTA, cfg["arquivos"][chave]))


def codigos(texto):
    return [x.strip() for x in texto.split(",") if x.strip()]


def eh_demo(cfg):
    return cfg["pje"].get("modo", "real").strip().lower() == "demo"


def ler_processos(cfg):
    """Lista de processos a consultar: um dict por número distinto, na ordem do arquivo.

    A origem (`[arquivos] processos`) pode ser:
      - um PDF (ex.: relatório exportado do software jurídico): os números CNJ são achados no texto;
      - uma planilha .xlsx com a coluna "Número do processo (CNJ)" (opcionais: "Tribunal", "Juízo");
      - um .txt/.csv com um número por linha.
    """
    from extrair_processos import extrair_de_arquivo, tribunal_do_cnj

    origem = caminho(cfg, "processos")
    if origem.lower().endswith(".xlsx"):
        from openpyxl import load_workbook
        wb = load_workbook(origem, read_only=True, data_only=True)
        ws = wb.active
        linhas = ws.iter_rows(values_only=True)
        idx = {nome: i for i, nome in enumerate(next(linhas))}
        brutos = []
        for r in linhas:
            numero = r[idx["Número do processo (CNJ)"]]
            if numero:
                brutos.append({"numero": str(numero).strip(),
                               "tribunal": r[idx["Tribunal"]] if "Tribunal" in idx else None,
                               "juizo": r[idx["Juízo"]] if "Juízo" in idx else None})
    else:
        brutos = [{"numero": n} for n in extrair_de_arquivo(origem)]

    vistos, saida = set(), []
    for b in brutos:
        digitos = re.sub(r"\D", "", b["numero"])
        if not digitos or digitos in vistos:
            continue
        vistos.add(digitos)
        saida.append({
            "numero": b["numero"],
            "digitos": digitos,
            "tribunal": b.get("tribunal") or tribunal_do_cnj(b["numero"]) or "",
            "juizo": b.get("juizo") or "",
        })
    return saida


# ---------------------------------------------------------------- credenciais (só no modo real)
ALVO_CREDENCIAL = "PJe TJPI (robo RPV)"


def _cred_api():
    import ctypes
    from ctypes import wintypes

    class CREDENTIAL(ctypes.Structure):
        _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                    ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME),
                    ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_char)),
                    ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                    ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]
    return ctypes, CREDENTIAL, ctypes.WinDLL("advapi32", use_last_error=True)


def gravar_senha_windows(senha, usuario=""):
    """Guarda a senha do PJe no Gerenciador de Credenciais do Windows (criptografada, só deste usuário)."""
    ctypes, CREDENTIAL, adv = _cred_api()
    blob = senha.encode("utf-16-le")
    c = CREDENTIAL()
    c.Type = 1                       # CRED_TYPE_GENERIC
    c.TargetName = ALVO_CREDENCIAL
    c.UserName = usuario
    c.CredentialBlobSize = len(blob)
    c.CredentialBlob = ctypes.cast(ctypes.create_string_buffer(blob, len(blob)), ctypes.POINTER(ctypes.c_char))
    c.Persist = 2                    # CRED_PERSIST_LOCAL_MACHINE
    if not adv.CredWriteW(ctypes.byref(c), 0):
        raise OSError(ctypes.get_last_error(), "CredWriteW falhou")


def ler_senha_windows():
    if os.name != "nt":
        return ""
    try:
        ctypes, CREDENTIAL, adv = _cred_api()
        p = ctypes.POINTER(CREDENTIAL)()
        if not adv.CredReadW(ALVO_CREDENCIAL, 1, 0, ctypes.byref(p)):
            return ""
        c = p.contents
        senha = ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize).decode("utf-16-le")
        adv.CredFree(p)
        return senha
    except Exception:
        return ""


def senha_pje():
    """Ordem: variável PJE_SENHA, Gerenciador de Credenciais do Windows, pergunta no terminal.
    A senha nunca é gravada em arquivo."""
    import getpass
    return (os.environ.get("PJE_SENHA") or ler_senha_windows()
            or getpass.getpass("Senha do PJe (não aparece na tela): "))


_CREDENCIAIS = {}


def cliente_mni(cfg):
    """ClienteMNI de verdade (pede CPF e senha uma vez) ou, no modo demo, o cliente com respostas gravadas."""
    if eh_demo(cfg):
        from mni_gravado import ClienteMNIGravado
        return ClienteMNIGravado(os.path.join(PASTA, cfg["pje"]["respostas_gravadas"]),
                                 cfg["pje"]["url_1g"], cfg["pje"]["url_2g"])
    from mni import ClienteMNI, so_digitos
    if not _CREDENCIAIS:
        cpf = so_digitos(os.environ.get("PJE_CPF") or cfg["pje"].get("cpf", "") or input("CPF do advogado no PJe: "))
        _CREDENCIAIS.update(cpf=cpf, senha=senha_pje())
    return ClienteMNI(_CREDENCIAIS["cpf"], _CREDENCIAIS["senha"], cfg["pje"]["url_1g"], cfg["pje"]["url_2g"])


def configurar_velocidade(cfg):
    """Aplica [pje] chamadas_por_segundo / max_chamadas_por_segundo ao limitador global do MNI."""
    from mni import LIMITE
    LIMITE.configurar(por_segundo=float(cfg["pje"].get("chamadas_por_segundo", "2.5")),
                      maximo=float(cfg["pje"].get("max_chamadas_por_segundo", "5")))


def banco(cfg):
    arq = caminho(cfg, "estado")
    os.makedirs(os.path.dirname(arq), exist_ok=True)
    con = sqlite3.connect(arq, timeout=60)
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript("""
    CREATE TABLE IF NOT EXISTS processos (
        numero TEXT PRIMARY KEY, situacao TEXT, mensagem TEXT,
        classe TEXT, orgao TEXT, derivados TEXT, atualizado TEXT);
    CREATE TABLE IF NOT EXISTS documentos (
        numero TEXT, grau TEXT, numero_doc TEXT, id TEXT, tipo TEXT, tipo_nome TEXT,
        descricao TEXT, data TEXT, sigilo TEXT, acao TEXT, arquivo TEXT, erro TEXT,
        especie TEXT, oficio_num TEXT, valor REAL, credor TEXT, cpf_credor TEXT,
        devedor TEXT, data_base TEXT, honorarios TEXT, local_data TEXT,
        PRIMARY KEY (numero_doc, grau, id));
    """)
    return con
