import random
import re
import sqlite3
import threading
import time
import uuid
import json
import webbrowser
import subprocess
import sys
from datetime import datetime
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

VALORES = ['4', '5', '6', '7', 'Q', 'J', 'K', 'A', '2', '3']
NAIPES = ['♦', '♠', '♥', '♣']

PORTA = 8080
DB_PATH = "truco.db"
SESSOES = {}
LOCK = threading.Lock()

# ====================== BANCO DE DADOS SQLITE ======================
def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS jogadores (
            email TEXT PRIMARY KEY,
            nome TEXT NOT NULL,
            vitorias INTEGER DEFAULT 0,
            derrotas INTEGER DEFAULT 0,
            pontos_totais INTEGER DEFAULT 0,
            partidas_jogadas INTEGER DEFAULT 0,
            ultimo_nivel TEXT DEFAULT 'iniciante',
            atualizado_em TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS historico_partidas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL,
            nome TEXT NOT NULL,
            oponente TEXT NOT NULL,
            nivel TEXT NOT NULL,
            pontos_jogador INTEGER NOT NULL,
            pontos_oponente INTEGER NOT NULL,
            resultado TEXT NOT NULL,
            data_hora TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()

def salvar_jogador_login(email, nome, nivel):
    email = email.strip().lower()
    agora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        INSERT OR IGNORE INTO jogadores (email, nome, vitorias, derrotas, pontos_totais, partidas_jogadas, ultimo_nivel, atualizado_em)
        VALUES (?, ?, 0, 0, 0, 0, ?, ?)
    """, (email, nome, nivel, agora))
    
    cur.execute("""
        UPDATE jogadores
        SET nome = ?, ultimo_nivel = ?, atualizado_em = ?
        WHERE email = ?
    """, (nome, nivel, agora, email))
    
    conn.commit()
    conn.close()

def obter_dados_jogador(email):
    if not email:
        return {"vitorias": 0, "derrotas": 0, "pontos_totais": 0, "partidas_jogadas": 0}
    email = email.strip().lower()
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        SELECT vitorias, derrotas, pontos_totais, partidas_jogadas
        FROM jogadores WHERE email = ?
    """, (email,))
    row = cur.fetchone()
    conn.close()
    if row:
        return {
            "vitorias": row[0],
            "derrotas": row[1],
            "pontos_totais": row[2],
            "partidas_jogadas": row[3]
        }
    return {"vitorias": 0, "derrotas": 0, "pontos_totais": 0, "partidas_jogadas": 0}

def obter_top_ranking():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        SELECT nome, vitorias, pontos_totais
        FROM jogadores
        ORDER BY vitorias DESC, pontos_totais DESC
        LIMIT 3
    """)
    rows = cur.fetchall()
    conn.close()
    return rows

def obter_ranking_completo(limite=10):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        SELECT nome, vitorias, derrotas, pontos_totais, partidas_jogadas
        FROM jogadores
        ORDER BY vitorias DESC, pontos_totais DESC
        LIMIT ?
    """, (limite,))
    rows = cur.fetchall()
    conn.close()
    return rows

def registrar_fim_partida_db():
    email = (ESTADO.get("p1_email", "") or "").strip().lower()
    if not email:
        return
    agora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    venceu = ESTADO["pontos_p1"] >= 12
    vit = 1 if venceu else 0
    der = 0 if venceu else 1
    pts = ESTADO["pontos_p1"]
    resultado = "Vitoria" if venceu else "Derrota"

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        UPDATE jogadores
        SET nome = ?,
            vitorias = vitorias + ?,
            derrotas = derrotas + ?,
            pontos_totais = pontos_totais + ?,
            partidas_jogadas = partidas_jogadas + 1,
            ultimo_nivel = ?,
            atualizado_em = ?
        WHERE email = ?
    """, (ESTADO["p1_nome"], vit, der, pts, ESTADO["nivel"], agora, email))

    cur.execute("""
        INSERT INTO historico_partidas (email, nome, oponente, nivel, pontos_jogador, pontos_oponente, resultado, data_hora)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (email, ESTADO["p1_nome"], ESTADO["p2_nome"], ESTADO["nivel"], ESTADO["pontos_p1"], ESTADO["pontos_p2"], resultado, agora))

    conn.commit()
    conn.close()

ESTADO = {
    "versao": 1,
    "nivel": "iniciante",
    "p1_nome": "Jogador",
    "p1_email": "",
    "p2_nome": "Bot",
    "iniciado": False,
    "pontos_p1": 0,
    "pontos_p2": 0,
    "mao_p1": [],
    "mao_p2": [],
    "vira": None,
    "manilha": "",
    "valor_mao": 1,
    "rodada_atual": 1,
    "historico_rodadas": [],
    "vencedor_primeira": None,
    "turno": "p1",
    "quem_comeca_mao": "p1",
    "quem_pediu_truco": None,
    "aguardando_truco_de": None,
    "mesa_p1": None,
    "mesa_p2": None,
    "ultimo_lance_id": 0,
    "status": "",
    "alerta_grito": "",
    "grito_valor": 0,
    "log": [],
    "fim_de_jogo": False,
    "god_mode": False
}

NIVEIS = {
    "iniciante":     {"nome": "🟢 Iniciante",     "bot": "Anônimo",         "forca": 0.35, "truco": 0.25},
    "intermediario": {"nome": "🟡 Intermediário", "bot": "Malandro",        "forca": 0.55, "truco": 0.45},
    "avancado":      {"nome": "🟠 Avançado",      "bot": "Veterano",        "forca": 0.75, "truco": 0.65},
    "mestre":        {"nome": "🔴 Mestre",        "bot": "Lenda do Boteco", "forca": 0.90, "truco": 0.80},
    "god":           {"nome": "⚡ GOD",           "bot": "DEUS DO TRUCO",   "forca": 1.00, "truco": 1.00}
}

EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")

def email_valido(email):
    # Apenas verifica se não está vazio. Sem travas de segurança.
    return bool(email and email.strip())

def atualizar_versao():
    ESTADO["versao"] += 1

def forca_carta(carta, manilha):
    valor, naipe = carta
    if valor == manilha:
        return 100 + NAIPES.index(naipe)
    return VALORES.index(valor)

def criar_partida(nome_jogador, nivel, email=""):
    info = NIVEIS.get(nivel, NIVEIS["iniciante"])
    ESTADO.update({
        "nivel": nivel,
        "god_mode": nivel == "god",
        "p1_nome": nome_jogador,
        "p1_email": email.strip().lower() if email else "",
        "p2_nome": info["bot"],
        "iniciado": True,
        "pontos_p1": 0,
        "pontos_p2": 0,
        "quem_comeca_mao": "p1",
        "log": [f"Partida: {nome_jogador} ({email}) vs {info['bot']}"],
        "fim_de_jogo": False,
        "alerta_grito": "",
        "grito_valor": 0
    })
    nova_mao()

def nova_mao():
    baralho = [[v, n] for v in VALORES for n in NAIPES]
    random.shuffle(baralho)
    
    ESTADO["mao_p1"] = [baralho.pop() for _ in range(3)]
    ESTADO["vira"] = baralho.pop()
    ESTADO["manilha"] = VALORES[(VALORES.index(ESTADO["vira"][0]) + 1) % len(VALORES)]
    
    # ===== A TRAPAÇA DO DEUS DO TRUCO =====
    if ESTADO["god_mode"]:
        ESTADO["mao_p2"] = [
            [ESTADO["manilha"], '♣'], # Zap
            [ESTADO["manilha"], '♥'], # Copas
            [ESTADO["manilha"], '♠']  # Espadão
        ]
    else:
        ESTADO["mao_p2"] = [baralho.pop() for _ in range(3)]
        
    ESTADO["valor_mao"] = 1
    ESTADO["rodada_atual"] = 1
    ESTADO["historico_rodadas"] = []
    ESTADO["vencedor_primeira"] = None
    ESTADO["quem_pediu_truco"] = None
    ESTADO["aguardando_truco_de"] = None
    ESTADO["mesa_p1"] = None
    ESTADO["mesa_p2"] = None
    ESTADO["turno"] = ESTADO["quem_comeca_mao"]
    ESTADO["alerta_grito"] = ""
    ESTADO["grito_valor"] = 0
    ESTADO["status"] = f"Vez de {ESTADO['p1_nome'] if ESTADO['turno']=='p1' else ESTADO['p2_nome']}"
    ESTADO["log"].append(f"--- {ESTADO['pontos_p1']}x{ESTADO['pontos_p2']} | Vira {ESTADO['vira'][0]}{ESTADO['vira'][1]} ---")
    atualizar_versao()
    if ESTADO["turno"] == "p2":
        threading.Timer(0.7, executar_jogada_cpu).start()

def finalizar_mao(vencedor):
    if ESTADO["god_mode"] and vencedor == "p1":
        vencedor = "p2"
    pts = ESTADO["valor_mao"]
    if vencedor == "p1":
        ESTADO["pontos_p1"] += pts
        ESTADO["status"] = f"Você levou a mão (+{pts})"
    elif vencedor == "p2":
        ESTADO["pontos_p2"] += pts
        ESTADO["status"] = f"{ESTADO['p2_nome']} levou a mão (+{pts})"
    else:
        ESTADO["status"] = "Empachou!"
    ESTADO["quem_comeca_mao"] = "p2" if ESTADO["quem_comeca_mao"] == "p1" else "p1"
    ESTADO["grito_valor"] = 0
    atualizar_versao()
    if ESTADO["pontos_p1"] >= 12 or ESTADO["pontos_p2"] >= 12:
        ESTADO["fim_de_jogo"] = True
        ESTADO["status"] = "🏆 Você venceu!" if ESTADO["pontos_p1"] >= 12 else f"💀 {ESTADO['p2_nome']} venceu"
        registrar_fim_partida_db()
        atualizar_versao()
    else:
        threading.Timer(1.5, nova_mao).start()

def avaliar_rodada():
    c1, c2 = ESTADO["mesa_p1"], ESTADO["mesa_p2"]
    
    if not c1 or not c2: return

    f1 = forca_carta(c1, ESTADO["manilha"])
    f2 = forca_carta(c2, ESTADO["manilha"])
    
    rodada = ESTADO["rodada_atual"]
    if f1 > f2:
        vencedor_rodada = "p1"
        ESTADO["turno"] = "p1"
    elif f2 > f1:
        vencedor_rodada = "p2"
        ESTADO["turno"] = "p2"
    else:
        vencedor_rodada = "empate"
    ESTADO["historico_rodadas"].append(vencedor_rodada)
    if rodada == 1:
        ESTADO["vencedor_primeira"] = vencedor_rodada
    pts_p1 = ESTADO["historico_rodadas"].count("p1")
    pts_p2 = ESTADO["historico_rodadas"].count("p2")
    ganhador = None
    if pts_p1 == 2: ganhador = "p1"
    elif pts_p2 == 2: ganhador = "p2"
    elif rodada >= 2 and vencedor_rodada == "empate" and ESTADO["vencedor_primeira"] in ("p1", "p2"):
        ganhador = ESTADO["vencedor_primeira"]
    elif rodada == 2 and ESTADO["vencedor_primeira"] == "empate" and vencedor_rodada in ("p1", "p2"):
        ganhador = vencedor_rodada
    elif rodada == 3:
        ganhador = "empate"
    
    if ganhador:
        threading.Timer(1.0, lambda: finalizar_mao(ganhador)).start()
    else:
        ESTADO["status"] = f"{rodada}ª rodada"
        atualizar_versao()
        threading.Timer(1.0, avancar_proxima_rodada).start()

def avancar_proxima_rodada():
    with LOCK:
        if ESTADO["fim_de_jogo"]: return
        ESTADO["rodada_atual"] += 1
        ESTADO["mesa_p1"] = ESTADO["mesa_p2"] = None
        ESTADO["alerta_grito"] = ""
        ESTADO["status"] = f"{ESTADO['rodada_atual']}ª rodada"
        atualizar_versao()
        if ESTADO["turno"] == "p2":
            threading.Timer(0.6, executar_jogada_cpu).start()

def executar_jogada_cpu():
    with LOCK:
        if ESTADO["fim_de_jogo"] or ESTADO["aguardando_truco_de"]: return
        mao = ESTADO["mao_p2"]
        if not mao: return
        info = NIVEIS[ESTADO["nivel"]]
        forca_total = sum(forca_carta(c, ESTADO["manilha"]) for c in mao)

        pode = ESTADO["valor_mao"] < 12 and ESTADO["quem_pediu_truco"] != "p2"
        limiar_forca = 45 if ESTADO["god_mode"] else 35
        prob_truco = 0.95 if ESTADO["god_mode"] else min(0.85, info["truco"] + 0.25)
        
        if pode and (forca_total >= limiar_forca or random.random() < 0.15) and random.random() < prob_truco:
            prox = 3 if ESTADO["valor_mao"] == 1 else ESTADO["valor_mao"] + 3
            ESTADO["aguardando_truco_de"] = "p1"
            ESTADO["grito_valor"] = prox
            ESTADO["alerta_grito"] = {3: "TRUCO!", 6: "SEIS!", 9: "NOVE!", 12: "DOZE!"}[prox]
            ESTADO["status"] = f"{ESTADO['p2_nome']} pediu {ESTADO['alerta_grito']}"
            atualizar_versao()
            return

        mao.sort(key=lambda c: forca_carta(c, ESTADO["manilha"]))
        if ESTADO["god_mode"]:
            escolhida = reversed(mao).__next__()
        else:
            if ESTADO["mesa_p1"]:
                escolhida = next((c for c in mao if forca_carta(c, ESTADO["manilha"]) > forca_carta(ESTADO["mesa_p1"], ESTADO["manilha"])), mao[0])
                if random.random() > info["forca"] and len(mao) > 1:
                    escolhida = random.choice(mao)
            else:
                escolhida = mao[-1] if random.random() < info["forca"] else mao[0]
        mao.remove(escolhida)
        ESTADO["mesa_p2"] = escolhida
        ESTADO["alerta_grito"] = ""
        atualizar_versao()
        if ESTADO["mesa_p1"]:
            avaliar_rodada()
        else:
            ESTADO["turno"] = "p1"
            ESTADO["status"] = "Sua vez"
            atualizar_versao()

def jogar_carta(_, idx):
    if ESTADO["turno"] != "p1" or ESTADO["aguardando_truco_de"] or ESTADO["fim_de_jogo"] or ESTADO["mesa_p1"]:
        return
    if not (0 <= idx < len(ESTADO["mao_p1"])): return
    carta = ESTADO["mao_p1"].pop(idx)
    ESTADO["mesa_p1"] = carta
    ESTADO["grito_valor"] = 0
    ESTADO["alerta_grito"] = ""
    atualizar_versao()
    if ESTADO["mesa_p2"]:
        avaliar_rodada()
    else:
        ESTADO["turno"] = "p2"
        ESTADO["status"] = f"Vez de {ESTADO['p2_nome']}"
        atualizar_versao()
        threading.Timer(0.6, executar_jogada_cpu).start()

def pedir_truco(_):
    if ESTADO["valor_mao"] >= 12 or ESTADO["quem_pediu_truco"] == "p1" or ESTADO["aguardando_truco_de"]:
        return
    prox = 3 if ESTADO["valor_mao"] == 1 else ESTADO["valor_mao"] + 3
    ESTADO["grito_valor"] = prox
    ESTADO["alerta_grito"] = {3: "TRUCO!", 6: "SEIS!", 9: "NOVE!", 12: "DOZE!"}[prox]
    info = NIVEIS[ESTADO["nivel"]]
    forca_cpu = sum(forca_carta(c, ESTADO["manilha"]) for c in ESTADO["mao_p2"])
    limiar_aceite = 40 + (1 - info["forca"]) * 25
    aceita = (ESTADO["god_mode"] or forca_cpu >= limiar_aceite or random.random() < min(0.90, info["truco"] + 0.25))
    if aceita:
        ESTADO["valor_mao"] = prox
        ESTADO["quem_pediu_truco"] = "p1"
        ESTADO["status"] = f"Aceito! Valendo {prox}"
        ESTADO["alerta_grito"] = "DESCE!"
        atualizar_versao()
        if ESTADO["turno"] == "p2":
            threading.Timer(0.8, executar_jogada_cpu).start()
    else:
        ESTADO["status"] = f"{ESTADO['p2_nome']} correu"
        finalizar_mao("p1")

def responder_truco(_, aceitou, aumentar=False):
    if ESTADO["aguardando_truco_de"] != "p1": return
    prox = 3 if ESTADO["valor_mao"] == 1 else ESTADO["valor_mao"] + 3
    ESTADO["aguardando_truco_de"] = None
    ESTADO["grito_valor"] = 0
    if aceitou:
        ESTADO["valor_mao"] = prox
        ESTADO["quem_pediu_truco"] = "p2"
        if aumentar and ESTADO["valor_mao"] < 12:
            pedir_truco("p1")
            return
        ESTADO["status"] = f"Você aceitou! Valendo {prox}"
        ESTADO["alerta_grito"] = "DESCE!"
        atualizar_versao()
        if ESTADO["turno"] == "p2":
            threading.Timer(0.7, executar_jogada_cpu).start()
    else:
        ESTADO["status"] = "Você correu"
        finalizar_mao("p2")

# ====================== CSS ======================
CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@500;600;700;800;900&display=swap');
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body {
    width: 100vw;
    height: 100vh;
    font-family: 'Inter', system-ui, sans-serif;
    background: #181a1f;
    color: #fff;
    overflow: hidden;
    user-select: none;
}

#app {
    width: 100vw;
    height: 100vh;
    background:
        radial-gradient(circle at 50% 35%, #2b3038 0%, #1c1f24 75%, #14161a 100%);
    display: flex;
    flex-direction: column;
    align-items: stretch;
    position: relative;
}

.top-bar {
    width: 100%;
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 12px 24px 8px;
}
.logo-wrap {
    display: flex;
    align-items: center;
    position: relative;
    font-weight: 900;
    font-size: 20px;
    letter-spacing: -0.5px;
}
.logo-cards {
    position: absolute;
    top: -9px;
    left: 42px;
    display: flex;
    gap: 1px;
}
.lc-red {
    width: 9px; height: 12px; background: #e11d48; border-radius: 2px;
    transform: rotate(-12deg); display: flex; align-items: center; justify-content: center;
    font-size: 6px; color: #fff;
}
.lc-gold {
    width: 9px; height: 12px; background: #eab308; border-radius: 2px;
    transform: rotate(10deg); margin-left: -2px;
}
.titulo-partida {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 3px;
    font-size: 14px;
    color: #e2e8f0;
    font-weight: 600;
}
.stats-db-bar {
    font-size: 11px;
    color: #facc15;
    background: rgba(250, 204, 21, 0.12);
    border: 1px solid rgba(250, 204, 21, 0.3);
    padding: 2px 12px;
    border-radius: 999px;
    font-weight: 700;
}
.top-icons { display: flex; gap: 16px; color: #cbd5e1; font-size: 18px; align-items: center; }
.top-icons span { cursor: pointer; transition: transform 0.15s; }
.top-icons span:hover { transform: scale(1.15); color: #fff; }

.placar-container {
    width: 100%;
    padding: 4px 20px 8px;
}
.placar-box {
    width: 100%;
    background: #2e3238;
    border-radius: 12px;
    display: grid;
    grid-template-columns: 1fr 1fr 1fr;
    padding: 10px 12px;
    box-shadow: 0 4px 12px rgba(0,0,0,0.25);
    border: 1px solid #383c44;
}
.placar-col {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
}
.placar-col:not(:last-child) {
    border-right: 1px solid #40454f;
}
.placar-col .label {
    font-size: 12px;
    color: #d1d5db;
    font-weight: 600;
}
.rodadas-dots { display: flex; gap: 8px; align-items: center; height: 28px; }
.dot {
    width: 22px; height: 22px; border-radius: 50%;
    background: #25282e; border: 1.5px solid #4b5563;
}
.dot.p1 { background: #22c58b; border-color: #22c58b; box-shadow: 0 0 8px rgba(34,197,139,0.5); }
.dot.p2 { background: #ef4444; border-color: #ef4444; box-shadow: 0 0 8px rgba(239,68,68,0.5); }
.dot.empate { background: #eab308; border-color: #eab308; }

.tento-circulo {
    width: 38px; height: 26px; border-radius: 13px;
    border: 1.5px solid #9a8448;
    background: #25282e;
    display: flex; align-items: center; justify-content: center;
    font-size: 14px; font-weight: 800; color: #facc15;
}
.pontos-row { display: flex; gap: 10px; align-items: center; height: 28px; }
.ponto-pill {
    width: 34px; height: 24px; border-radius: 12px;
    display: flex; align-items: center; justify-content: center;
    font-weight: 800; font-size: 13px; color: #fff;
}
.ponto-pill.p1 { background: #1ea87a; }
.ponto-pill.p2 { background: #e11d48; }

.main {
    flex: 1;
    width: 100%;
    position: relative;
    display: flex;
    flex-direction: column;
    align-items: stretch;
    justify-content: space-between;
    padding: 4px 0 0;
}
.mesa-wrapper {
    width: 100%;
    flex: 1;
    min-height: 360px;
    position: relative;
    display: flex;
    justify-content: center;
    align-items: center;
    perspective: 950px;
    padding: 0 18px;
}
.mesa {
    width: 100%;
    height: 94%;
    background-color: #165217;
    background-image:
        radial-gradient(ellipse at 50% 45%, rgba(42, 130, 44, 0.72) 0%, rgba(22, 82, 23, 0.85) 62%, rgba(10, 44, 11, 0.98) 100%),
        repeating-linear-gradient(45deg, rgba(255,255,255,0.015) 0px, rgba(255,255,255,0.015) 2px, transparent 2px, transparent 6px);
    border-radius: 38px;
    border: 9px solid #b59b4c;
    box-shadow:
        inset 0 0 0 2px #786327,
        inset 0 0 0 14px rgba(181, 155, 76, 0.14),
        inset 0 0 65px rgba(0,0,0,0.5),
        0 18px 35px rgba(0,0,0,0.65);
    transform: rotateX(14deg);
    transform-origin: center top;
    position: relative;
    display: flex;
    align-items: center;
    justify-content: center;
    overflow: hidden;
}

.mesa-linha-interna {
    position: absolute;
    inset: 18px;
    border: 1.5px dashed rgba(250, 204, 21, 0.25);
    border-radius: 26px;
    pointer-events: none;
}
.mesa-canto {
    position: absolute;
    font-size: 22px;
    color: rgba(250, 204, 21, 0.2);
    font-weight: 900;
    pointer-events: none;
}
.mesa-canto.tl { top: 24px; left: 28px; }
.mesa-canto.tr { top: 24px; right: 28px; }
.mesa-canto.bl { bottom: 24px; left: 28px; }
.mesa-canto.br { bottom: 24px; right: 28px; }

.mesa-anel-central {
    position: absolute;
    width: 240px;
    height: 185px;
    border-radius: 50%;
    border: 2px solid rgba(250, 204, 21, 0.16);
    background: radial-gradient(circle, rgba(255,255,255,0.03) 0%, transparent 70%);
    pointer-events: none;
}

.marca-mesa {
    position: absolute;
    bottom: 34px;
    font-size: 30px;
    font-weight: 900;
    color: rgba(255,255,255,0.08);
    letter-spacing: -0.5px;
    pointer-events: none;
}

.manilha-badge {
    position: absolute;
    top: 10px;
    right: 28px;
    background: rgba(20, 24, 28, 0.85);
    border: 1.5px solid #b59b4c;
    border-radius: 12px;
    padding: 6px 12px;
    display: flex;
    align-items: center;
    gap: 8px;
    z-index: 25;
    box-shadow: 0 4px 12px rgba(0,0,0,0.45);
}
.manilha-badge .m-lbl {
    font-size: 10px;
    text-transform: uppercase;
    color: #d1d5db;
    font-weight: 700;
    letter-spacing: 0.6px;
}
.manilha-badge .m-val {
    font-size: 16px;
    font-weight: 900;
    color: #facc15;
}

.oponente-area {
    position: absolute;
    top: 4px;
    left: 28px;
    display: flex;
    align-items: flex-start;
    gap: 8px;
    z-index: 25;
}
.avatar-box {
    display: flex;
    flex-direction: column;
    align-items: center;
    position: relative;
}
.avatar-circulo {
    width: 58px; height: 58px; border-radius: 50%;
    background: #3a3f47;
    display: flex; align-items: center; justify-content: center;
    font-size: 28px;
    position: relative;
    box-shadow: 0 4px 10px rgba(0,0,0,0.5);
    transition: box-shadow 0.3s, transform 0.3s;
}
.avatar-circulo.opp { border: 3px solid #9f3a4b; }
.avatar-circulo.jug { border: 3px solid #2b7a5e; }
.avatar-circulo.turno-ativo {
    box-shadow: 0 0 0 4px rgba(250, 204, 21, 0.35), 0 0 18px #facc15;
    transform: scale(1.04);
}
.badge-som {
    position: absolute; top: -4px; right: -6px;
    width: 24px; height: 24px; border-radius: 50%;
    background: #fff; color: #111; font-size: 12px;
    display: flex; align-items: center; justify-content: center;
    box-shadow: 0 2px 5px rgba(0,0,0,0.4);
}
.badge-chat {
    position: absolute; top: -12px; left: 50%; transform: translateX(-50%);
    width: 32px; height: 24px; border-radius: 6px;
    background: #fff; color: #222; font-size: 13px;
    display: flex; align-items: center; justify-content: center;
    box-shadow: 0 2px 6px rgba(0,0,0,0.4);
}
.nome-tag {
    margin-top: -6px;
    background: #3b3e45;
    color: #e5e7eb;
    font-size: 11px;
    font-weight: 600;
    padding: 2px 10px;
    border-radius: 8px;
    border: 1px solid #525660;
    z-index: 2;
}
.cartas-opp {
    display: flex;
    gap: 4px;
    margin-top: 14px;
}
.carta-mini-verso {
    width: 26px; height: 36px;
    background: #7f1d1d;
    border: 1.5px solid #d4af37;
    border-radius: 3px;
    box-shadow: 0 2px 4px rgba(0,0,0,0.4);
}
.jogador-area {
    position: absolute;
    bottom: 24px;
    right: 28px;
    z-index: 25;
}

.centro-mesa {
    position: absolute;
    top: 50%;
    left: 0; right: 0;
    transform: translateY(-54%);
    display: flex;
    flex-direction: column;
    align-items: center;
    z-index: 15;
    pointer-events: none;
}
.grito-bg {
    position: absolute;
    top: 4px;
    font-size: 54px;
    font-weight: 900;
    color: rgba(255,255,255,0.14);
    letter-spacing: 2px;
    text-transform: uppercase;
    white-space: nowrap;
}
.monte-vira {
    display: flex;
    align-items: center;
    justify-content: center;
    position: relative;
    margin-bottom: 12px;
}
.vira-wrap {
    transform: rotate(-4deg);
    margin-right: -8px;
    z-index: 2;
}
.baralho-stack {
    position: relative;
    width: 48px; height: 68px;
    z-index: 3;
}
.baralho-stack .camada {
    position: absolute;
    width: 48px; height: 68px;
    background: #fff;
    border-radius: 5px;
    border: 1px solid #cbd5e1;
}
.baralho-stack .camada:nth-child(1) { top: 0; left: 4px; }
.baralho-stack .camada:nth-child(2) { top: 0; left: 2px; }
.baralho-topo {
    position: relative;
    width: 48px; height: 68px;
    background: #fff;
    border-radius: 5px;
    padding: 3px;
    box-shadow: 0 4px 10px rgba(0,0,0,0.45);
}
.baralho-miolo {
    width: 100%; height: 100%;
    background: #7f1d1d;
    border: 1.5px solid #d4af37;
    border-radius: 3px;
    background-image: radial-gradient(#991b1b 20%, transparent 20%);
    background-size: 6px 6px;
}

.cartas-duelo {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 8px;
    min-height: 150px;
    justify-content: center;
}

.carta {
    width: 68px; height: 96px;
    background: #f8fafc;
    border-radius: 7px;
    position: relative;
    box-shadow: 0 6px 14px rgba(0,0,0,0.45);
    border: 1px solid #cbd5e1;
    transition: transform 0.18s ease, box-shadow 0.18s ease;
    pointer-events: auto;
    overflow: hidden;
}
.carta.jogavel { cursor: pointer; }
.carta.jogavel:hover {
    transform: translateY(-12px);
    box-shadow: 0 12px 22px rgba(0,0,0,0.6), 0 0 0 2px #facc15;
}
.carta.jogavel:active { transform: translateY(-16px) scale(1.04); }
.carta.manilha-glow {
    border: 1.5px solid #eab308;
    box-shadow: 0 0 14px rgba(250, 204, 21, 0.55);
}

.carta.pequena { width: 48px; height: 68px; border-radius: 5px; }
.carta.mesa-card { width: 58px; height: 80px; border-radius: 6px; animation: dropCard 0.22s ease-out; }
@keyframes dropCard {
    from { opacity: 0; transform: scale(1.22) translateY(-10px); }
    to   { opacity: 1; transform: scale(1) translateY(0); }
}

.carta .top-left {
    position: absolute;
    top: 4px; left: 5px;
    display: flex;
    flex-direction: column;
    align-items: center;
    line-height: 1;
}
.carta .val-peq { font-size: 13px; font-weight: 800; }
.carta .naipe-peq { font-size: 13px; margin-top: 1px; }

.carta .val-grande {
    position: absolute;
    bottom: 2px; right: 6px;
    font-size: 36px;
    font-weight: 800;
    line-height: 1;
    letter-spacing: -1px;
}
.carta .figura-bg {
    position: absolute;
    bottom: 0; right: 2px;
    font-size: 46px;
    opacity: 0.25;
    line-height: 1;
}

.carta.pequena .val-peq { font-size: 10px; }
.carta.pequena .naipe-peq { font-size: 10px; }
.carta.pequena .val-grande { font-size: 24px; bottom: 2px; right: 4px; }

.carta.mesa-card .val-peq { font-size: 11px; }
.carta.mesa-card .naipe-peq { font-size: 11px; }
.carta.mesa-card .val-grande { font-size: 30px; bottom: 2px; right: 5px; }

.vermelha { color: #b91c1c; }
.preta { color: #1e293b; }

.painel-inferior {
    width: 100%;
    background: linear-gradient(to top, #1b1e23 78%, rgba(27,30,35,0.88) 100%);
    padding: 8px 20px 16px;
    display: flex;
    flex-direction: column;
    align-items: center;
    z-index: 35;
    border-top: 1px solid rgba(255,255,255,0.08);
}
.status-texto {
    font-size: 12px;
    color: #e5e7eb;
    background: rgba(255,255,255,0.06);
    padding: 3px 14px;
    border-radius: 999px;
    margin-bottom: 8px;
    font-weight: 600;
}
.mao-jogador {
    display: flex;
    justify-content: center;
    gap: 14px;
    margin-bottom: 12px;
    min-height: 96px;
}
.acoes {
    width: 100%;
    display: flex;
    gap: 12px;
    justify-content: center;
}
.btn-acao {
    flex: 1;
    height: 48px;
    border-radius: 10px;
    border: none;
    font-weight: 700;
    font-size: 15px;
    cursor: pointer;
    transition: transform 0.12s, filter 0.12s;
    box-shadow: 0 3px 8px rgba(0,0,0,0.35);
}
.btn-acao:active { transform: scale(0.96); }
.btn-recusar { background: #5c3a3e; color: #e2e8f0; }
.btn-aceitar { background: #677d54; color: #f8fafc; }
.btn-truco { background: #73654e; color: #f8fafc; }
.btn-truco.ativo { background: #8c7853; color: #fff; }

.btn-truco-lateral {
    position: fixed;
    right: 18px;
    bottom: 120px;
    width: 58px;
    height: 58px;
    border-radius: 50%;
    border: 2px solid #facc15;
    background: radial-gradient(circle at 35% 30%, #a16207, #713f12);
    color: #fde047;
    font-weight: 900;
    font-size: 11px;
    line-height: 1.05;
    text-align: center;
    cursor: pointer;
    z-index: 60;
    box-shadow: 0 6px 18px rgba(0,0,0,0.6), 0 0 0 4px rgba(250,204,21,0.15);
    transition: transform 0.15s, box-shadow 0.15s;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 4px;
}
.btn-truco-lateral:hover {
    transform: scale(1.08) rotate(-3deg);
    box-shadow: 0 8px 22px rgba(0,0,0,0.7), 0 0 0 6px rgba(250,204,21,0.28);
}
.btn-truco-lateral:active { transform: scale(0.94); }

.grito-overlay {
    position: fixed;
    inset: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    pointer-events: none;
    z-index: 200;
}
.grito-overlay .grito-texto {
    font-size: 96px;
    font-weight: 900;
    letter-spacing: 4px;
    text-transform: uppercase;
    color: #fde047;
    text-shadow:
        0 0 20px rgba(250,204,21,0.9),
        0 0 40px rgba(250,204,21,0.6),
        0 6px 18px rgba(0,0,0,0.8);
    animation: gritoPop 1.4s cubic-bezier(0.22, 1, 0.36, 1) forwards;
}
.grito-overlay .grito-texto.desce {
    color: #22c58b;
    text-shadow:
        0 0 20px rgba(34,197,139,0.9),
        0 0 40px rgba(34,197,139,0.6),
        0 6px 18px rgba(0,0,0,0.8);
}
@keyframes gritoPop {
    0%   { opacity: 0; transform: scale(0.4) rotate(-8deg); }
    25%  { opacity: 1; transform: scale(1.25) rotate(3deg); }
    55%  { opacity: 1; transform: scale(1.0) rotate(0deg); }
    100% { opacity: 0; transform: scale(1.6) rotate(0deg); }
}

.menu-fullscreen {
    width: 100vw;
    height: 100vh;
    position: relative;
    display: flex;
    align-items: center;
    justify-content: center;
    background:
        radial-gradient(circle at 20% 20%, rgba(22, 101, 52, 0.45) 0%, transparent 45%),
        radial-gradient(circle at 80% 80%, rgba(180, 130, 30, 0.25) 0%, transparent 50%),
        radial-gradient(circle at 50% 50%, #14261c 0%, #0b110e 100%);
    overflow: hidden;
    padding: 16px;
}
.bg-pattern {
    position: absolute;
    inset: 0;
    background-image:
        linear-gradient(rgba(212, 175, 55, 0.04) 1px, transparent 1px),
        linear-gradient(90deg, rgba(212, 175, 55, 0.04) 1px, transparent 1px);
    background-size: 48px 48px;
    pointer-events: none;
}
.floating-suits {
    position: absolute;
    inset: 0;
    pointer-events: none;
    overflow: hidden;
}
.suit-particle {
    position: absolute;
    bottom: -60px;
    font-size: 28px;
    opacity: 0.12;
    animation: floatUp linear infinite;
}
@keyframes floatUp {
    0%   { transform: translateY(0) rotate(0deg); opacity: 0; }
    15%  { opacity: 0.16; }
    85%  { opacity: 0.16; }
    100% { transform: translateY(-115vh) rotate(360deg); opacity: 0; }
}

.deco-cards {
    position: absolute;
    top: 24px;
    right: 28px;
    display: flex;
    pointer-events: auto;
    opacity: 0.85;
    cursor: pointer;
    transition: transform 0.2s;
}
.deco-cards:hover {
    transform: scale(1.1);
    opacity: 1;
}
.deco-card {
    width: 54px; height: 76px;
    background: #f8fafc;
    border-radius: 8px;
    border: 2px solid #d4af37;
    box-shadow: 0 10px 25px rgba(0,0,0,0.6);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    font-weight: 900;
    font-size: 20px;
}
.deco-card.c1 { transform: rotate(-14deg); color: #1e293b; }
.deco-card.c2 { transform: rotate(8deg); margin-left: -18px; color: #b91c1c; }

.menu-card {
    position: relative;
    z-index: 10;
    width: 100%;
    max-width: 500px;
    background: rgba(24, 29, 27, 0.82);
    backdrop-filter: blur(18px);
    -webkit-backdrop-filter: blur(18px);
    border: 1.5px solid rgba(212, 175, 55, 0.38);
    border-radius: 26px;
    padding: 26px 26px;
    box-shadow:
        0 25px 60px rgba(0, 0, 0, 0.75),
        inset 0 1px 0 rgba(255, 255, 255, 0.1);
    animation: cardEntrance 0.55s cubic-bezier(0.22, 1, 0.36, 1);
}
@keyframes cardEntrance {
    from { opacity: 0; transform: translateY(24px) scale(0.97); }
    to   { opacity: 1; transform: translateY(0) scale(1); }
}

.menu-header {
    text-align: center;
    margin-bottom: 16px;
}
.menu-badge {
    display: inline-block;
    padding: 4px 12px;
    border-radius: 999px;
    background: rgba(212, 175, 55, 0.15);
    border: 1px solid rgba(212, 175, 55, 0.4);
    color: #facc15;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 1.2px;
    text-transform: uppercase;
    margin-bottom: 6px;
}
.menu-header h1 {
    font-size: 36px;
    font-weight: 900;
    letter-spacing: -1px;
    background: linear-gradient(135deg, #ffffff 30%, #fde047 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
}
.menu-header p {
    color: #9ca3af;
    font-size: 12px;
    margin-top: 3px;
}

.ranking-strip {
    display: flex;
    justify-content: center;
    gap: 8px;
    flex-wrap: wrap;
    margin-bottom: 14px;
}
.rank-pill {
    background: rgba(255, 255, 255, 0.05);
    border: 1px solid rgba(212, 175, 55, 0.25);
    border-radius: 999px;
    padding: 4px 10px;
    font-size: 11px;
    color: #e5e7eb;
    font-weight: 600;
}

.campo-grupo {
    margin-bottom: 12px;
}
.campo-label {
    display: flex;
    justify-content: space-between;
    font-size: 12px;
    font-weight: 700;
    color: #d1d5db;
    margin-bottom: 5px;
}
.input-row {
    display: flex;
    gap: 8px;
}
.menu-input {
    width: 100%;
    padding: 11px 14px;
    border-radius: 12px;
    border: 1.5px solid rgba(255, 255, 255, 0.12);
    background: rgba(15, 19, 17, 0.85);
    color: #fff;
    font-size: 14px;
    outline: none;
    transition: border-color 0.2s, box-shadow 0.2s;
}
.menu-input:focus {
    border-color: #eab308;
    box-shadow: 0 0 0 3px rgba(234, 179, 8, 0.18);
}
.menu-input.valido { border-color: #22c55e; }
.menu-input.invalido { border-color: #ef4444; }
.btn-random {
    padding: 0 14px;
    border-radius: 12px;
    border: 1.5px solid rgba(212, 175, 55, 0.4);
    background: linear-gradient(135deg, rgba(212, 175, 55, 0.22), rgba(212, 175, 55, 0.08));
    color: #fde047;
    font-size: 18px;
    cursor: pointer;
    transition: transform 0.18s, background 0.2s;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
}
.btn-random:hover {
    background: rgba(212, 175, 55, 0.32);
    transform: rotate(15deg) scale(1.05);
}
.btn-random:active { transform: scale(0.94); }
.email-feedback {
    font-size: 11px;
    margin-top: 4px;
    min-height: 15px;
    font-weight: 600;
}
.email-feedback.ok { color: #4ade80; }
.email-feedback.err { color: #f87171; }

.niveis-titulo {
    font-size: 12px;
    font-weight: 700;
    color: #d1d5db;
    margin: 10px 0 7px;
}
.niveis-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 8px;
    margin-bottom: 16px;
}
.nivel-btn {
    padding: 10px 10px;
    border-radius: 14px;
    background: rgba(15, 19, 17, 0.75);
    border: 1.5px solid rgba(255, 255, 255, 0.1);
    color: #e2e8f0;
    cursor: pointer;
    transition: all 0.2s ease;
    text-align: left;
    display: flex;
    flex-direction: column;
    gap: 2px;
}
.nivel-btn:hover:not(.locked) {
    transform: translateY(-2px);
    border-color: rgba(234, 179, 8, 0.55);
}
.nivel-btn.selected {
    border-color: #facc15;
    background: linear-gradient(135deg, rgba(234, 179, 8, 0.22), rgba(22, 101, 52, 0.25));
    box-shadow: 0 0 18px rgba(234, 179, 8, 0.2);
}
.nivel-btn .n-top { font-weight: 800; font-size: 13px; }
.nivel-btn .n-sub { font-size: 11px; color: #9ca3af; }
.nivel-btn.god {
    grid-column: 1 / -1;
    flex-direction: row;
    align-items: center;
    justify-content: space-between;
}
.nivel-btn.locked { opacity: 0.42; cursor: not-allowed; }

.menu-actions {
    display: flex;
    gap: 10px;
}
.btn-entrar {
    flex: 1;
    padding: 14px;
    border-radius: 14px;
    border: none;
    background: linear-gradient(135deg, #16a34a 0%, #15803d 100%);
    color: white;
    font-weight: 800;
    font-size: 15px;
    letter-spacing: 0.3px;
    cursor: pointer;
    box-shadow: 0 8px 22px rgba(22, 163, 74, 0.4);
    transition: transform 0.15s, filter 0.2s, opacity 0.2s;
}
.btn-entrar:hover:not(:disabled) {
    filter: brightness(1.08);
    transform: translateY(-1px);
}
.btn-entrar:disabled {
    opacity: 0.45;
    cursor: not-allowed;
    box-shadow: none;
}
.btn-fs {
    width: 50px;
    border-radius: 14px;
    border: 1.5px solid rgba(255, 255, 255, 0.15);
    background: rgba(255, 255, 255, 0.06);
    color: #e5e7eb;
    font-size: 18px;
    cursor: pointer;
    transition: background 0.2s;
}
.btn-fs:hover { background: rgba(255, 255, 255, 0.14); }
</style>
"""

def html_carta(carta, jogavel=False, onclick="", extra_cls=""):
    if not carta:
        return ''
    v, n = carta
    cor = "vermelha" if n in "♦♥" else "preta"
    eh_manilha = (v == ESTADO.get("manilha"))
    cls = f"carta {extra_cls} {'jogavel' if jogavel else ''} {'manilha-glow' if eh_manilha else ''} {cor}".strip()
    figura = '<div class="figura-bg">♚</div>' if v in ('Q', 'J', 'K') else ''
    return f'''
    <div class="{cls}" onclick="{onclick}">
        <div class="top-left">
            <span class="val-peq">{v}</span>
            <span class="naipe-peq">{n}</span>
        </div>
        {figura}
        <div class="val-grande">{v}</div>
    </div>'''

def gerar_conteudo():
    if not ESTADO["iniciado"]:
        return {"html": "", "versao": 0, "grito": 0}

    stats_db = obter_dados_jogador(ESTADO["p1_email"])

    dots = ""
    for i in range(3):
        cls = ESTADO["historico_rodadas"][i] if i < len(ESTADO["historico_rodadas"]) else ""
        dots += f'<div class="dot {cls}"></div>'

    cartas_opp = "".join(['<div class="carta-mini-verso"></div>' for _ in ESTADO["mao_p2"]])

    carta_p2_html = html_carta(ESTADO["mesa_p2"], extra_cls="mesa-card") if ESTADO["mesa_p2"] else ""
    carta_p1_html = html_carta(ESTADO["mesa_p1"], extra_cls="mesa-card") if ESTADO["mesa_p1"] else ""
    vira_html = html_carta(ESTADO["vira"], extra_cls="pequena") if ESTADO["vira"] else ""

    minha_vez = (ESTADO["turno"] == "p1" and not ESTADO["aguardando_truco_de"]
                 and not ESTADO["fim_de_jogo"] and not ESTADO["mesa_p1"])
    mao_html = ""
    for i, c in enumerate(ESTADO["mao_p1"]):
        mao_html += html_carta(c, jogavel=minha_vez, onclick=f"acao('/jogar',{{idx:{i}}})")

    grito_txt = ""
    if ESTADO["grito_valor"] == 3: grito_txt = "TRUCO!"
    elif ESTADO["grito_valor"] == 6: grito_txt = "SEIS!"
    elif ESTADO["grito_valor"] == 9: grito_txt = "NOVE!"
    elif ESTADO["grito_valor"] == 12: grito_txt = "DOZE!"
    elif ESTADO["alerta_grito"]:
        grito_txt = ESTADO["alerta_grito"]

    botoes = ""
    botao_lateral = ""
    overlay_grito = ""

    if ESTADO["alerta_grito"] and not ESTADO["fim_de_jogo"]:
        cls_desce = " desce" if ESTADO["alerta_grito"] == "DESCE!" else ""
        overlay_grito = f'''
        <div class="grito-overlay">
            <div class="grito-texto{cls_desce}">{ESTADO["alerta_grito"]}</div>
        </div>'''

    if ESTADO["fim_de_jogo"]:
        botoes = '''
            <button class="btn-acao btn-aceitar" onclick="acao('/reiniciar')">Jogar Novamente</button>
        '''
    elif ESTADO["aguardando_truco_de"] == "p1":
        prox = 3 if ESTADO["valor_mao"] == 1 else ESTADO["valor_mao"] + 3
        prox_aumentar = prox + 3
        btn_aumentar = ""
        if prox < 12:
            nome_aum = {6: "Seis!", 9: "Nove!", 12: "Doze!"}[prox_aumentar]
            btn_aumentar = f'<button class="btn-acao btn-truco ativo" onclick="acao(\'/responder\',{{aceitou:1,aumentar:1}})">{nome_aum}</button>'
        botoes = f'''
            <button class="btn-acao btn-recusar" onclick="acao('/responder',{{aceitou:0}})">Recusar</button>
            <button class="btn-acao btn-aceitar" onclick="acao('/responder',{{aceitou:1}})">Aceitar</button>
            {btn_aumentar}
        '''
    else:
        pode_trucar = (ESTADO["valor_mao"] < 12 and
                       ESTADO["quem_pediu_truco"] != "p1" and
                       minha_vez)
        if pode_trucar:
            prox = 3 if ESTADO["valor_mao"] == 1 else ESTADO["valor_mao"] + 3
            nome_botao = {3: "TRUCO", 6: "SEIS", 9: "NOVE", 12: "DOZE"}[prox]
            botao_lateral = f'''
            <button class="btn-truco-lateral" onclick="acao('/truco')">{nome_botao}<br>!</button>
            '''

    opp_turno_cls = "turno-ativo" if ESTADO["turno"] == "p2" and not ESTADO["fim_de_jogo"] else ""
    jug_turno_cls = "turno-ativo" if minha_vez else ""

    html = f"""
    <div class="top-bar">
        <div class="logo-wrap">
            <div class="logo-cards">
                <div class="lc-red">♥</div>
                <div class="lc-gold"></div>
            </div>
            playtruco
        </div>
        <div class="titulo-partida">
            <span>Partida Paulista</span>
            <span class="stats-db-bar">🏆 {stats_db['vitorias']} Vitórias &nbsp;|&nbsp; ⭐ {stats_db['pontos_totais']} Pts &nbsp;|&nbsp; 🃏 {stats_db['partidas_jogadas']} Partidas</span>
        </div>
        <div class="top-icons">
            <span title="Tela Cheia" onclick="toggleFullScreen()">⛶</span>
            <span>🔊</span>
            <span>⚙️</span>
            <span onclick="localStorage.removeItem('truco_token'); location.href='/sair?token='+TOKEN">✕</span>
        </div>
    </div>

    <div class="placar-container">
        <div class="placar-box">
            <div class="placar-col">
                <div class="label">Rodadas</div>
                <div class="rodadas-dots">{dots}</div>
            </div>
            <div class="placar-col">
                <div class="label">Tentos</div>
                <div class="tento-circulo">{ESTADO['valor_mao']}</div>
            </div>
            <div class="placar-col">
                <div class="label">Pontos</div>
                <div class="pontos-row">
                    <div class="ponto-pill p1">{ESTADO['pontos_p1']}</div>
                    <div class="ponto-pill p2">{ESTADO['pontos_p2']}</div>
                </div>
            </div>
        </div>
    </div>

    <div class="main">
        <div class="mesa-wrapper">
            <div class="oponente-area">
                <div class="avatar-box">
                    <div class="avatar-circulo opp {opp_turno_cls}">
                        🧑🏽
                        <div class="badge-som">🔊</div>
                    </div>
                    <div class="nome-tag">{ESTADO['p2_nome']}</div>
                </div>
                <div class="cartas-opp">{cartas_opp}</div>
            </div>

            <div class="manilha-badge">
                <span class="m-lbl">Manilha</span>
                <span class="m-val">{ESTADO['manilha']}</span>
            </div>

            <div class="mesa">
                <div class="mesa-linha-interna"></div>
                <div class="mesa-canto tl">♣</div>
                <div class="mesa-canto tr">♥</div>
                <div class="mesa-canto bl">♠</div>
                <div class="mesa-canto br">♦</div>
                <div class="mesa-anel-central"></div>
                <div class="marca-mesa">playtruco</div>
            </div>

            <div class="centro-mesa">
                <div class="grito-bg">{grito_txt}</div>
                <div class="monte-vira">
                    <div class="vira-wrap">{vira_html}</div>
                    <div class="baralho-stack">
                        <div class="camada"></div>
                        <div class="camada"></div>
                        <div class="baralho-topo">
                            <div class="baralho-miolo"></div>
                        </div>
                    </div>
                </div>
                <div class="cartas-duelo">
                    {carta_p2_html}
                    {carta_p1_html}
                </div>
            </div>

            <div class="jogador-area">
                <div class="avatar-box">
                    <div class="badge-chat">💬</div>
                    <div class="avatar-circulo jug {jug_turno_cls}">🧑🏻</div>
                    <div class="nome-tag">{ESTADO['p1_nome']}</div>
                </div>
            </div>
        </div>

        <div class="painel-inferior">
            <div class="status-texto">{ESTADO['status']}</div>
            <div class="mao-jogador">{mao_html}</div>
            <div class="acoes">{botoes}</div>
        </div>
    </div>
    {botao_lateral}
    {overlay_grito}
    """
    return {
        "html": html,
        "versao": ESTADO["versao"],
        "grito": ESTADO["grito_valor"]
    }

def pagina_login(erro_msg=""):
    alerta = f'<div class="email-feedback err" style="margin-bottom:10px;text-align:center">{erro_msg}</div>' if erro_msg else ""
    top_players = obter_top_ranking()
    medalhas = ["🥇", "🥈", "🥉"]
    ranking_html = ""
    if top_players:
        itens = []
        for idx, (r_nome, r_vit, r_pts) in enumerate(top_players):
            itens.append(f'<span class="rank-pill">{medalhas[idx]} {r_nome}: {r_vit}V ({r_pts}pts)</span>')
        ranking_html = f'<div class="ranking-strip">{"".join(itens)}</div>'

    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<title>Play Truco — Clube Oficial</title>
{CSS}
</head>
<body>
<div class="menu-fullscreen">
    <div class="bg-pattern"></div>
    <div class="floating-suits" id="suits"></div>

    <!-- CARTAS DECORATIVAS COM O BOTÃO SECRETO -->
    <div class="deco-cards" onclick="desbloquearGod()" title="Código Secreto">
        <div class="deco-card c1">4♣</div>
        <div class="deco-card c2">7♥</div>
    </div>

    <div class="menu-card">
        <div class="menu-header">
            <div class="menu-badge">♠ Clube Paulista Oficial ♥</div>
            <h1>playtruco</h1>
            <p>Seus pontos e vitórias ficam salvos no banco de dados</p>
        </div>

        <div style="text-align:center;margin-bottom:10px">
            <a href="/ranking" style="color:#facc15;font-size:12px;font-weight:700;text-decoration:none;border:1px solid rgba(250,204,21,0.4);padding:5px 12px;border-radius:999px;background:rgba(250,204,21,0.08)">🏆 Ver Ranking Completo</a>
        </div>

        {ranking_html}
        {alerta}

        <div class="campo-grupo">
            <div class="campo-label">
                <span>Seu Apelido na Mesa</span>
                <span style="color:#facc15;cursor:pointer" onclick="gerarNome()">🎲 Sortear nome</span>
            </div>
            <div class="input-row">
                <input type="text" class="menu-input" id="nome" placeholder="Digite ou sorteie um apelido" maxlength="14" value="ReiDoZap">
                <button type="button" class="btn-random" title="Gerar nome aleatório" onclick="gerarNome()">🎲</button>
            </div>
        </div>

        <div class="campo-grupo">
            <div class="campo-label">
                <span>E-mail do Jogador</span>
                <span style="color:#9ca3af;font-weight:500">Salva seu histórico</span>
            </div>
            <!-- Removido o required e regex no JS, agora aceita qualquer coisa -->
            <input type="text" class="menu-input" id="email" placeholder="Digite qualquer coisa" oninput="validarEmail()">
            <div class="email-feedback" id="emailFeedback"></div>
        </div>

        <div class="niveis-titulo">Selecione seu Oponente</div>
        <div class="niveis-grid" id="niveis">
            <div class="nivel-btn selected" data-n="iniciante">
                <span class="n-top">🟢 Iniciante</span>
                <span class="n-sub">vs Anônimo</span>
            </div>
            <div class="nivel-btn" data-n="intermediario">
                <span class="n-top">🟡 Intermediário</span>
                <span class="n-sub">vs Malandro</span>
            </div>
            <div class="nivel-btn" data-n="avancado">
                <span class="n-top">🟠 Avançado</span>
                <span class="n-sub">vs Veterano</span>
            </div>
            <div class="nivel-btn" data-n="mestre">
                <span class="n-top">🔴 Mestre</span>
                <span class="n-sub">vs Lenda do Boteco</span>
            </div>
            <!-- Botão do God fica escondido no CSS, mas ativa se o código for inserido -->
            <div class="nivel-btn god locked" data-n="god" id="godBtn" style="display: none;">
                <span class="n-top">⚡ MODO GOD</span>
                <span class="n-sub">vs DEUS DO TRUCO</span>
            </div>
        </div>

        <div class="menu-actions">
            <button type="button" class="btn-fs" title="Alternar Tela Cheia" onclick="toggleFullScreen()">⛶</button>
            <button type="button" class="btn-entrar" id="btnEntrar" onclick="entrar()" disabled>Entrar na Mesa ➔</button>
        </div>
    </div>
</div>

<script>
const NOMES_ALEATORIOS = [
    "ReiDoZap", "Truqueiro", "Blefador", "AsDeEspadas", "ZapMestre",
    "MalandroSP", "PatoBrabo", "GatoMestre", "ViraSete", "Carteiro",
    "CortaManilha", "SeisLadrão", "TioDoTruco", "FacaNaBota", "CoringaBR"
];

let nivel = "iniciante";

const suitsContainer = document.getElementById("suits");
const naipes = ["♠", "♥", "♦", "♣"];
for (let i = 0; i < 18; i++) {{
    const el = document.createElement("div");
    el.className = "suit-particle";
    const naipe = naipes[i % 4];
    el.textContent = naipe;
    el.style.left = (Math.random() * 100) + "vw";
    el.style.color = (naipe === "♥" || naipe === "♦") ? "#ef4444" : "#facc15";
    el.style.fontSize = (20 + Math.random() * 24) + "px";
    el.style.animationDuration = (10 + Math.random() * 14) + "s";
    el.style.animationDelay = (-Math.random() * 15) + "s";
    suitsContainer.appendChild(el);
}}

function gerarNome() {{
    const atual = document.getElementById("nome").value;
    let novo = atual;
    while (novo === atual) {{
        novo = NOMES_ALEATORIOS[Math.floor(Math.random() * NOMES_ALEATORIOS.length)];
    }}
    const input = document.getElementById("nome");
    input.value = novo;
    input.style.transform = "scale(1.03)";
    setTimeout(() => input.style.transform = "scale(1)", 150);
}}

// Apenas verifica se o campo não está vazio
function validarEmail() {{
    const input = document.getElementById("email");
    const fb = document.getElementById("emailFeedback");
    const btn = document.getElementById("btnEntrar");
    const val = input.value.trim();

    if (!val) {{
        input.classList.remove("valido", "invalido");
        fb.textContent = "";
        btn.disabled = true;
        return false;
    }}
    
    input.classList.remove("invalido");
    input.classList.add("valido");
    fb.className = "email-feedback ok";
    fb.textContent = "✓ Pronto para jogar!";
    btn.disabled = false;
    return true;
}}

document.querySelectorAll(".nivel-btn").forEach(b => {{
    b.onclick = () => {{
        if (b.classList.contains("locked")) return;
        document.querySelectorAll(".nivel-btn").forEach(x => x.classList.remove("selected"));
        b.classList.add("selected");
        nivel = b.dataset.n;
    }};
}});

function toggleFullScreen() {{
    if (!document.fullscreenElement) {{
        document.documentElement.requestFullscreen().catch(() => {{}});
    }} else {{
        document.exitFullscreen().catch(() => {{}});
    }}
}}

function entrar() {{
    if (!validarEmail()) return;
    const nome = document.getElementById("nome").value.trim() || "Jogador";
    const email = document.getElementById("email").value.trim();
    location.href = "/login?nome=" + encodeURIComponent(nome)
                  + "&email=" + encodeURIComponent(email)
                  + "&nivel=" + nivel;
}}

function desbloquearGod() {{
    const codigo = prompt("🔒 ACESSO RESTRITO AO DEUS DO TRUCO.\\nDigite a senha:");
    if (codigo === "negrI2024") {{
        const godBtn = document.getElementById("godBtn");
        godBtn.classList.remove("locked");
        godBtn.style.display = "flex"; 
        godBtn.click(); 
        alert("⚡ MODO GOD DESBLOQUEADO!\\nO DEUS DO TRUCO te espera na mesa.");
    }} else if (codigo !== null) {{
        alert("❌ Acesso negado. Os deuses não te reconhecem.");
    }}
}}

gerarNome();

// ===== AUTO LOGIN (CONTINUAR AO SAIR) =====
const tokenSalvo = localStorage.getItem("truco_token");
if (tokenSalvo) {{
    fetch("/estado?token=" + tokenSalvo)
        .then(r => r.json())
        .then(d => {{
            if (d.sessao_invalida) {{
                localStorage.removeItem("truco_token");
            }} else if (d.html) {{
                location.href = "/jogo?token=" + tokenSalvo;
            }}
        }}).catch(() => {{}});
}}
</script>
</body>
</html>"""

def pagina_jogo(token):
    dados = gerar_conteudo()
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<title>Play Truco</title>
{CSS}
</head>
<body>
<div id="app">{dados['html']}</div>

<script>
const TOKEN = "{token}";
localStorage.setItem("truco_token", TOKEN);
let versao = {dados['versao']};

function toggleFullScreen() {{
    if (!document.fullscreenElement) {{
        document.documentElement.requestFullscreen().catch(() => {{}});
    }} else {{
        document.exitFullscreen().catch(() => {{}});
    }}
}}

document.addEventListener("click", function ativarFsAuto() {{
    if (!document.fullscreenElement) {{
        document.documentElement.requestFullscreen().catch(() => {{}});
    }}
    document.removeEventListener("click", ativarFsAuto);
}}, {{ once: true }});

function acao(rota, extra={{}}) {{
    const qs = new URLSearchParams({{token: TOKEN, t: Date.now(), ...extra}});
    fetch(rota + "?" + qs, {{cache: "no-store"}})
        .then(r => r.json())
        .then(d => {{
            if (d.sessao_invalida) {{
                localStorage.removeItem("truco_token");
                location.href = "/";
            }} else if (d.html) {{
                document.getElementById("app").innerHTML = d.html;
                versao = d.versao;
            }}
        }});
}}

setInterval(() => {{
    const qs = new URLSearchParams({{token: TOKEN, v: versao, t: Date.now()}});
    fetch("/estado?" + qs, {{cache: "no-store"}})
        .then(r => r.json())
        .then(d => {{
            if (d.sessao_invalida) {{
                localStorage.removeItem("truco_token");
                location.href = "/";
            }} else if (d.atualizado && d.html) {{
                document.getElementById("app").innerHTML = d.html;
                versao = d.versao;
            }}
        }}).catch(()=>{{}});
}}, 450);
</script>
</body>
</html>"""

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args): pass

    def json(self, data):
        self.send_response(200)
        self.send_header("Content-type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_GET(self):
        parsed = urlparse(self.path)
        rota = parsed.path
        params = parse_qs(parsed.query)
        token = params.get("token", [None])[0]
        sessao = SESSOES.get(token)

        with LOCK:
            if rota == "/sair":
                if token and token in SESSOES:
                    SESSOES.pop(token, None)
                self.send_response(303)
                self.send_header("Location", "/")
                self.end_headers()
                return

            if rota == "/perfil":
                email = params.get("email", [""])[0].strip().lower()
                conn = sqlite3.connect(DB_PATH)
                cur = conn.cursor()
                cur.execute("SELECT nome, vitorias, derrotas, pontos_totais, partidas_jogadas FROM jogadores WHERE email = ?", (email,))
                row = cur.fetchone()
                conn.close()
                if row:
                    self.json({
                        "encontrado": True,
                        "nome": row[0],
                        "vitorias": row[1],
                        "derrotas": row[2],
                        "pontos_totais": row[3],
                        "partidas_jogadas": row[4]
                    })
                else:
                    self.json({"encontrado": False})
                return

            if rota == "/ranking":
                top = obter_ranking_completo(10)
                medalhas = ["🥇", "🥈", "🥉"]
                linhas = ""
                for idx, (nome, vit, der, pts, pj) in enumerate(top):
                    med = medalhas[idx] if idx < 3 else f"{idx+1}º"
                    linhas += f'''
                    <div style="display:flex;align-items:center;gap:12px;background:rgba(255,255,255,0.05);border:1px solid rgba(250,204,21,0.2);border-radius:12px;padding:10px 14px;margin-bottom:8px">
                        <span style="font-size:20px;width:32px;text-align:center">{med}</span>
                        <span style="flex:1;font-weight:700;color:#fff">{nome}</span>
                        <span style="color:#4ade80;font-weight:700">{vit}V</span>
                        <span style="color:#f87171;font-weight:600">{der}D</span>
                        <span style="color:#facc15;font-weight:700">⭐ {pts} pts</span>
                        <span style="color:#9ca3af;font-size:11px">{pj} jogos</span>
                    </div>'''
                if not linhas:
                    linhas = '<p style="color:#9ca3af;text-align:center">Nenhum jogador ainda.</p>'
                html_rank = f"""<!DOCTYPE html><html lang="pt-BR"><head><meta charset="UTF-8">
                <meta name="viewport" content="width=device-width, initial-scale=1.0">
                <title>Ranking — Play Truco</title>{CSS}</head>
                <body><div class="menu-fullscreen"><div class="bg-pattern"></div>
                <div class="menu-card" style="max-width:560px">
                    <div class="menu-header">
                        <div class="menu-badge">🏆 Hall da Fama</div>
                        <h1>Ranking</h1>
                        <p>Top 10 por vitórias</p>
                    </div>
                    {linhas}
                    <a href="/" style="display:block;text-align:center;margin-top:14px;color:#facc15;font-weight:700;text-decoration:none">← Voltar</a>
                </div></div></body></html>"""
                self.send_response(200)
                self.send_header("Content-type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(html_rank.encode())
                return

            if rota == "/login":
                nome = params.get("nome", ["Jogador"])[0][:14]
                email = params.get("email", [""])[0].strip().lower()
                nivel = params.get("nivel", ["iniciante"])[0]

                # Se o e-mail estiver vazio, usa o nome como fallback
                if not email:
                    email = nome.lower().replace(" ", "") + "@local"

                if nivel not in NIVEIS: nivel = "iniciante"
                salvar_jogador_login(email, nome, nivel)
                tok = str(uuid.uuid4())
                SESSOES[tok] = {"nome": nome, "email": email}
                criar_partida(nome, nivel, email)
                self.send_response(303)
                self.send_header("Location", f"/jogo?token={tok}")
                self.end_headers()
                return

            if rota == "/" or not sessao:
                self.send_response(200)
                self.send_header("Content-type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(pagina_login().encode())
                return

            if rota == "/jogo":
                self.send_response(200)
                self.send_header("Content-type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(pagina_jogo(token).encode())
                return

            if rota == "/estado":
                v = int(params.get("v", [0])[0])
                if v != ESTADO["versao"]:
                    d = gerar_conteudo()
                    d["atualizado"] = True
                    self.json(d)
                else:
                    self.json({"atualizado": False})
                return

            if rota == "/jogar" and "idx" in params:
                jogar_carta("p1", int(params["idx"][0]))
                self.json(gerar_conteudo())
            elif rota == "/truco":
                pedir_truco("p1")
                self.json(gerar_conteudo())
            elif rota == "/responder":
                aceitou = params.get("aceitou", ["0"])[0] == "1"
                aumentar = params.get("aumentar", ["0"])[0] == "1"
                responder_truco("p1", aceitou, aumentar)
                self.json(gerar_conteudo())
            elif rota == "/reiniciar":
                criar_partida(ESTADO["p1_nome"], ESTADO["nivel"], ESTADO["p1_email"])
                self.json(gerar_conteudo())
            else:
                self.send_response(404)
                self.end_headers()

if __name__ == "__main__":
    init_db()

    def abrir_chrome():
        time.sleep(1.2)
        url = f"http://localhost:{PORTA}"
        try:
            subprocess.Popen(f'start chrome --start-fullscreen "{url}"', shell=True)
        except:
            try:
                webbrowser.get("chrome").open(url)
            except:
                webbrowser.open(url)

    print("=" * 55)
    print("  PLAY TRUCO - Tela Cheia & Banco de Dados SQLite")
    print(f"  Banco de dados: {DB_PATH}")
    print(f"  Abrindo no Google Chrome → http://localhost:{PORTA}")
    print("=" * 55)

    threading.Thread(target=abrir_chrome, daemon=True).start()

    servidor = ThreadingHTTPServer(("0.0.0.0", PORTA), Handler)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor encerrado.")
        servidor.server_close()
