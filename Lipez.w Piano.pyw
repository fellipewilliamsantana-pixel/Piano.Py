"""
Piano Virtual em Python

TOCAR
  - Teclas brancas: 1234567890 qwertyuiop asdfghjkl zxcvbnm  (61 teclas, C2 a C7)
  - Teclas pretas:  Shift + a tecla branca (ex.: Shift+1 = C#)
  - Mouse: clique/arraste nas teclas
  - Espaço: liga/desliga sustain     Setas ← →: transpose (-10 a +10)
  - Setas ↑ ↓: volume                F1: rótulos (teclas/notas)
  - F8 / F9: instrumento anterior/próximo   Esc: sair

GRAVADOR
  - F2: gravar / parar (a gravação é salva sozinha em Documentos\\Piano Virtual)
  - F3: ouvir a última gravação      Botões: Salvar MIDI / Salvar WAV

MIDI PLAYER
  - F4: abrir arquivo .mid           F5: play/pause      F6: parar
  - Tab: velocidade (0.5x, 0.75x, 1x, 1.5x)

MODO APRENDER
  - F7: as notas caem, toque as teclas verdes. A música espera você acertar.
    Use Tab (velocidade 0.5x) para o modo lento. Mostra pontos e precisão.

SOM DO PIANO
  - "Piano Yamaha C5" usa gravações reais de um piano de cauda Yamaha C5
    (Salamander Grand Piano, de Alexander Holm, licença CC-BY 3.0).
    São baixadas sozinhas na primeira vez (precisa de internet, ~5 MB) e
    ficam em Documentos\\Piano Virtual\\Samples Yamaha C5.

CONFIGURAÇÕES (F10)
  - Volume, Reverb, Chorus, Sustain (duração das notas), Latência e
    Saída de áudio (ex.: "CABLE Input" do VB-Cable, para o piano sair no microfone)

Requisitos: Python 3 (pygame-ce e numpy são instalados automaticamente)
Salve como .pyw e dê dois cliques para abrir sem a janela do CMD.
"""
import bisect
import json
import os
import struct
import subprocess
import sys
import time
import traceback
import wave

# Rodando como .pyw (sem janela do CMD)? Então não há console para mostrar mensagens.
SEM_CONSOLE = sys.stdout is None or sys.stderr is None


def avisar(titulo, texto, erro=False):
    """Mostra uma mensagem numa janelinha (sem CMD) ou no console (com CMD)."""
    if SEM_CONSOLE:
        import tkinter
        from tkinter import messagebox
        raiz = tkinter.Tk()
        raiz.withdraw()
        raiz.attributes("-topmost", True)
        (messagebox.showerror if erro else messagebox.showinfo)(titulo, texto, parent=raiz)
        raiz.destroy()
    else:
        print(texto)
        if erro:
            input("\nPressione Enter para sair...")


def mostrar_erro(titulo):
    avisar(titulo, traceback.format_exc()[-1500:], erro=True)


def garantir_dependencias():
    """Instala pygame-ce e numpy automaticamente se não estiverem instalados."""
    # "pygame-ce" é a versão da comunidade do pygame (mesmo "import pygame"),
    # com instaladores prontos para as versões novas do Python (3.14, 3.15...)
    faltando = []
    for modulo, pacote in (("numpy", "numpy"), ("pygame", "pygame-ce")):
        try:
            __import__(modulo)
        except ImportError:
            faltando.append(pacote)
    if faltando:
        avisar("Piano Virtual", f"Vou instalar: {', '.join(faltando)} (só na primeira vez).\n"
                                "Clique OK e aguarde um pouco, o piano abre em seguida.")
        python = sys.executable
        if python.lower().endswith("pythonw.exe"):
            python = python[:-len("pythonw.exe")] + "python.exe"
        sem_janela = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        resultado = subprocess.run(
            [python, "-m", "pip", "install", "--only-binary=:all:", *faltando],
            capture_output=True, text=True, creationflags=sem_janela)
        if resultado.returncode != 0:
            raise RuntimeError("Falha ao instalar:\n" + resultado.stdout[-800:] + resultado.stderr[-800:])


if __name__ == "__main__":
    try:
        garantir_dependencias()
    except Exception:
        mostrar_erro("Piano Virtual - erro ao instalar bibliotecas")
        sys.exit(1)

import numpy as np
import pygame

# =============================================================================
# Constantes
# =============================================================================
SR = 44100
NOTA_MIN, NOTA_MAX = 21, 108          # sons gerados (piano de 88 teclas)
TECLA_MIN, TECLA_MAX = 36, 96         # teclas na tela (C2 a C7)
TRANSPOSE_MAX = 10
VELOCIDADES = [0.5, 0.75, 1.0, 1.5]
PIANO_REAL = "Piano Yamaha C5"
INSTRUMENTOS = [PIANO_REAL, "Electric Piano", "Synth", "Music Box", "Organ", "8-bit", "Piano Sintetizado"]
PROGRAMA_GM = {PIANO_REAL: 0, "Piano Sintetizado": 0, "Electric Piano": 4, "Synth": 81,
               "Music Box": 10, "Organ": 16, "8-bit": 80}

# Gravações reais de um piano de cauda Yamaha C5: "Salamander Grand Piano",
# de Alexander Holm, licença CC-BY 3.0. Uma gravação a cada 3 notas, de A0 a C8.
SAMPLES_URL = "https://tonejs.github.io/audio/salamander/"
NOTAS_SAMPLE = list(range(21, 109, 3))
NOMES_ARQ = ["C", "Cs", "D", "Ds", "E", "F", "Fs", "G", "Gs", "A", "As", "B"]
BUFFERS = [64, 128, 256, 512, 1024, 2048]

TECLAS_BRANCAS = "1234567890qwertyuiopasdfghjklzxcvbnm"
SHIFT_US = {"1": "!", "2": "@", "3": "#", "4": "$", "5": "%",
            "6": "^", "7": "&", "8": "*", "9": "(", "0": ")"}
NOMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

# Layout
LB, AB = 34, 210            # tecla branca
LP, AP = 22, 130            # tecla preta
MARGEM = 20
LARGURA = len(TECLAS_BRANCAS) * LB + 2 * MARGEM
ROLL_Y, ROLL_H = 96, 250    # área das notas caindo
TOPO = ROLL_Y + ROLL_H + 4  # topo do teclado
ALTURA = TOPO + AB + 34
JANELA = 3.0                # segundos de música visíveis na área das notas

COR_FUNDO = (30, 32, 40)
COR_PAINEL = (22, 24, 30)
COR_TEXTO = (230, 230, 235)
COR_TEXTO2 = (165, 170, 185)
COR_BRANCA = (250, 250, 250)
COR_PRETA = (20, 20, 20)
COR_USUARIO_B, COR_USUARIO_P = (120, 190, 255), (60, 130, 220)
COR_PLAYER_B, COR_PLAYER_P = (200, 150, 255), (140, 80, 210)
COR_ALVO_B, COR_ALVO_P = (110, 225, 130), (40, 160, 70)
COR_PROX_B, COR_PROX_P = (255, 240, 170), (150, 130, 50)
COR_BOTAO, COR_BOTAO_HOVER = (55, 60, 75), (75, 82, 100)

PASTA_DADOS = os.path.join(os.path.expanduser("~"), "Documents", "Piano Virtual")
PASTA_GRAVACOES = os.path.join(PASTA_DADOS, "Gravações")
ARQ_CONFIG = os.path.join(PASTA_DADOS, "config.json")
PASTA_SAMPLES = os.path.join(PASTA_DADOS, "Samples Yamaha C5")

CONFIG_PADRAO = {"instrumento": PIANO_REAL, "volume": 80, "reverb": 20,
                 "chorus": 0, "sustain": 100, "buffer": 256, "saida": None}


def listar_saidas():
    """Nomes dos dispositivos de saída de áudio (alto-falantes, fones, VB-Cable...)."""
    try:
        from pygame._sdl2 import audio as sdl2_audio
        return list(sdl2_audio.get_audio_device_names(False))
    except Exception:
        return []


def nome_nota(midi):
    return f"{NOMES[midi % 12]}{midi // 12 - 1}"


def frequencia(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def dobrar(midi):
    """Traz uma nota para dentro do teclado da tela mudando de oitava."""
    while midi < TECLA_MIN:
        midi += 12
    while midi > TECLA_MAX:
        midi -= 12
    return midi


def tempo_fmt(seg):
    seg = max(0, int(seg))
    return f"{seg // 60:02d}:{seg % 60:02d}"


def carregar_config():
    cfg = dict(CONFIG_PADRAO)
    try:
        with open(ARQ_CONFIG, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    if cfg["instrumento"] not in INSTRUMENTOS:
        cfg["instrumento"] = INSTRUMENTOS[0]
    if cfg["buffer"] not in BUFFERS:
        cfg["buffer"] = 256
    return cfg


def salvar_config(cfg):
    try:
        os.makedirs(PASTA_DADOS, exist_ok=True)
        with open(ARQ_CONFIG, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass


# =============================================================================
# Síntese de som (cada instrumento é gerado por matemática, sem arquivos)
# =============================================================================
DURACOES = {"Piano Sintetizado": 3.0, "Electric Piano": 2.5, "Synth": 2.5,
            "Music Box": 2.0, "Organ": 3.0, "8-bit": 2.0}


def sintetizar(instr, freq, sus):
    """Gera a onda (mono) de uma nota. sus = multiplicador de duração."""
    n = int(SR * DURACOES[instr] * sus)
    t = np.arange(n) / SR
    y = np.zeros(n)
    nyq = SR / 2

    if instr == "Piano Sintetizado":
        inarm = 0.0004
        for h, a in enumerate([1.0, 0.6, 0.35, 0.25, 0.15, 0.1, 0.06, 0.04], start=1):
            fh = freq * h * np.sqrt(1 + inarm * h * h)
            if fh >= nyq:
                break
            dec = (1.2 + 0.6 * h + freq / 400) / sus
            y += a * np.sin(2 * np.pi * fh * t) * np.exp(-dec * t)
        ataque = 0.003

    elif instr == "Electric Piano":
        indice = 2.5 * np.exp(-4 * t)  # FM: brilho no ataque que vai suavizando
        w = 2 * np.pi * freq
        y = np.sin(w * t + indice * np.sin(w * t)) * np.exp(-(0.9 + freq / 700) / sus * t)
        if 7 * freq < nyq:
            y += 0.25 * np.sin(7 * w * t) * np.exp(-30 * t)
        ataque = 0.002

    elif instr == "Synth":
        for desafinar in (1.0, 1.006):  # dois "osciladores" levemente desafinados
            for h in range(1, 13):
                fh = freq * desafinar * h
                if fh >= nyq:
                    break
                y += (1 / h) * np.sin(2 * np.pi * fh * t) * np.exp(-0.25 * h * t / sus)
        y *= np.exp(-0.35 * t / sus)
        ataque = 0.01

    elif instr == "Music Box":
        for razao, a, d in ((1, 1.0, 2.5), (2.0, 0.3, 5), (3.0, 0.15, 8), (5.4, 0.08, 14)):
            fh = freq * razao
            if fh < nyq:
                y += a * np.sin(2 * np.pi * fh * t) * np.exp(-d * (1 + freq / 1500) / sus * t)
        ataque = 0.001

    elif instr == "Organ":
        for razao, a in ((0.5, 0.5), (1, 1.0), (2, 0.6), (3, 0.35), (4, 0.25), (6, 0.12), (8, 0.1)):
            fh = freq * razao
            if fh < nyq:
                y += a * np.sin(2 * np.pi * fh * t)
        y *= 1 + 0.06 * np.sin(2 * np.pi * 5.5 * t)  # leve tremolo
        ataque = 0.015

    else:  # 8-bit: onda quadrada
        y = np.sign(np.sin(2 * np.pi * freq * t)) * 0.6 * np.exp(-0.6 * t / sus)
        ataque = 0.002

    na = max(1, min(n, int(ataque * SR)))
    y[:na] *= np.linspace(0, 1, na)
    return y


_IR = None


def resposta_impulso():
    """Resposta de uma 'sala' artificial, usada para o reverb."""
    global _IR
    if _IR is None:
        n = int(1.8 * SR)
        t = np.arange(n) / SR
        rng = np.random.default_rng(7)
        ir = rng.standard_normal((n, 2)) * np.exp(-t / 0.4)[:, None]
        kernel = np.ones(6) / 6  # suaviza os agudos do reverb
        for c in range(2):
            ir[:, c] = np.convolve(ir[:, c], kernel, mode="same")
        ir[: int(0.012 * SR)] = 0  # pré-atraso
        ir /= np.sqrt((ir ** 2).sum(axis=0))
        _IR = ir
    return _IR


def efeitos(est, reverb, chorus):
    """Aplica chorus e reverb num array estéreo (n, 2)."""
    n = len(est)
    est = np.array(est, dtype=np.float64)
    if chorus > 0:
        t = np.arange(n) / SR
        idx = np.arange(n)
        original = est.copy()
        for c, fase in ((0, 0.0), (1, np.pi / 2)):
            atraso = (0.018 + 0.004 * np.sin(2 * np.pi * 0.9 * t + fase)) * SR
            atrasado = np.interp(idx - atraso, idx, original[:, c], left=0, right=0)
            est[:, c] = original[:, c] + chorus * 0.7 * atrasado
    if reverb > 0:
        ir = resposta_impulso()
        m = n + len(ir) - 1
        nfft = 1 << (m - 1).bit_length()
        molhado = np.fft.irfft(np.fft.rfft(est, nfft, axis=0) * np.fft.rfft(ir, nfft, axis=0),
                               nfft, axis=0)[:m]
        seco = np.zeros((m, 2))
        seco[:n] = est
        est = seco * (1 - 0.4 * reverb) + molhado * reverb * 0.9
    return est


_SAMPLES = {}  # nota MIDI -> gravação (float, estéreo)


def arquivo_sample(midi):
    return f"{NOMES_ARQ[midi % 12]}{midi // 12 - 1}.mp3"


def baixar_samples(progresso=None):
    """Baixa as gravações do Yamaha C5 (só na primeira vez, ~5 MB)."""
    import urllib.request
    os.makedirs(PASTA_SAMPLES, exist_ok=True)
    for i, midi in enumerate(NOTAS_SAMPLE):
        if progresso:
            progresso(i, len(NOTAS_SAMPLE))
        destino = os.path.join(PASTA_SAMPLES, arquivo_sample(midi))
        if os.path.exists(destino) and os.path.getsize(destino) > 1000:
            continue
        req = urllib.request.Request(SAMPLES_URL + arquivo_sample(midi),
                                     headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            dados = r.read()
        with open(destino + ".tmp", "wb") as f:
            f.write(dados)
        os.replace(destino + ".tmp", destino)


def carregar_samples(progresso=None):
    """Lê as gravações (mp3) para a memória. Precisa do mixer iniciado."""
    if len(_SAMPLES) == len(NOTAS_SAMPLE):
        return
    brutos = {}
    for i, midi in enumerate(NOTAS_SAMPLE):
        if progresso:
            progresso(i, len(NOTAS_SAMPLE))
        som = pygame.mixer.Sound(os.path.join(PASTA_SAMPLES, arquivo_sample(midi)))
        a = pygame.sndarray.array(som).astype(np.float32) / 32768
        if a.ndim == 1:
            a = np.column_stack([a, a])
        a = a[:, :2]
        # corta o silêncio do começo do mp3 (deixa a tecla responder na hora)
        acima = np.nonzero(np.max(np.abs(a), axis=1) > 0.003)[0]
        if len(acima):
            a = a[max(0, acima[0] - 20):]
        brutos[midi] = a
    # deixa a gravação mais forte com pico 0.45, mantendo o equilíbrio natural entre as notas
    pico = max(float(np.max(np.abs(a))) for a in brutos.values()) or 1.0
    for midi, a in brutos.items():
        _SAMPLES[midi] = a * (0.45 / pico)


def nota_sampleada(midi, sus):
    """Pega a gravação mais próxima e ajusta a afinação (no máximo 1 semitom)."""
    base = min(NOTAS_SAMPLE, key=lambda s: abs(s - midi))
    x = _SAMPLES[base]
    razao = 2 ** ((midi - base) / 12)
    n = min(int((len(x) - 1) / razao), int(6.0 * sus * SR))
    if razao == 1:
        est = np.array(x[:n], dtype=np.float64)
    else:
        pos = np.arange(n) * razao
        idx = np.arange(len(x))
        est = np.column_stack([np.interp(pos, idx, x[:, c]) for c in range(2)])
    nf = min(n, int(0.4 * SR))
    est[-nf:] *= np.linspace(1, 0, nf)[:, None]
    return est


PASTA_CACHE = os.path.join(PASTA_DADOS, "Cache")
VERSAO_CACHE = "1"
MAX_CACHES = 6  # guarda as últimas 6 combinações de ajustes (~50-80 MB cada)


def arquivo_cache(cfg):
    import hashlib
    chave = "|".join(str(cfg[k]) for k in ("instrumento", "reverb", "chorus", "sustain")) + "|" + VERSAO_CACHE
    return os.path.join(PASTA_CACHE, "notas_" + hashlib.md5(chave.encode()).hexdigest()[:12] + ".npz")


def existe_cache(cfg):
    return os.path.exists(arquivo_cache(cfg))


def ler_cache(cfg):
    caminho = arquivo_cache(cfg)
    try:
        with np.load(caminho) as z:
            dados, cortes = z["dados"], z["cortes"]
        if len(cortes) != NOTA_MAX - NOTA_MIN + 2:
            return None
        os.utime(caminho)  # marca como usado recentemente
        return [dados[cortes[i]:cortes[i + 1]] for i in range(len(cortes) - 1)]
    except Exception:
        return None


def salvar_cache(cfg, notas):
    try:
        os.makedirs(PASTA_CACHE, exist_ok=True)
        caminho = arquivo_cache(cfg)
        cortes = np.cumsum([0] + [len(n) for n in notas])
        with open(caminho + ".tmp", "wb") as f:
            np.savez(f, dados=np.concatenate(notas), cortes=cortes)
        os.replace(caminho + ".tmp", caminho)
        antigos = sorted((os.path.join(PASTA_CACHE, a) for a in os.listdir(PASTA_CACHE)
                          if a.endswith(".npz")), key=os.path.getmtime, reverse=True)
        for a in antigos[MAX_CACHES:]:
            os.remove(a)
    except Exception:
        pass  # sem cache: só demora mais na próxima vez


def renderizar_nota(instr, midi, cfg):
    """Nota pronta (estéreo, float) com efeitos."""
    if instr == PIANO_REAL and not _SAMPLES:
        try:
            carregar_samples()  # ex.: exportar WAV quando as notas vieram do cache
        except Exception:
            _SAMPLES.clear()
            instr = "Piano Sintetizado"  # gravações não disponíveis
    if instr == PIANO_REAL:
        est = efeitos(nota_sampleada(midi, cfg["sustain"] / 100), cfg["reverb"] / 100, cfg["chorus"] / 100)
        pico = np.max(np.abs(est))
        if pico > 0.9:
            est *= 0.9 / pico
    else:
        y = sintetizar(instr, frequencia(midi), cfg["sustain"] / 100)
        est = efeitos(np.column_stack([y, y]), cfg["reverb"] / 100, cfg["chorus"] / 100)
        pico = np.max(np.abs(est))
        if pico > 0:
            est *= 0.3 / pico
    nf = min(len(est), int(0.03 * SR))
    est[-nf:] *= np.linspace(1, 0, nf)[:, None]
    return est


def release_ms(cfg):
    return max(60, int(250 * cfg["sustain"] / 100))


def ganho(vel, cfg):
    return cfg["volume"] / 100 * (0.3 + 0.7 * vel / 127)


# =============================================================================
# Arquivos MIDI (leitura e escrita, sem bibliotecas extras)
# =============================================================================
class Musica:
    """Lista de notas: (inicio_seg, fim_seg, midi, velocidade, instrumento|None)."""

    def __init__(self, notas, nome):
        self.notas = sorted(notas, key=lambda n: (n[0], n[2]))
        self.nome = nome
        self.inicios = [n[0] for n in self.notas]
        self.duracao = max((n[1] for n in self.notas), default=0)
        self.maxdur = max((n[1] - n[0] for n in self.notas), default=0)


def _ler_vlq(dados, i):
    valor = 0
    while True:
        b = dados[i]
        i += 1
        valor = (valor << 7) | (b & 0x7F)
        if not b & 0x80:
            return valor, i


def importar_midi(caminho):
    with open(caminho, "rb") as f:
        dados = f.read()
    if dados[:4] != b"MThd":
        raise ValueError("Não é um arquivo MIDI válido.")
    tam = struct.unpack(">I", dados[4:8])[0]
    _, ntracks, divisao = struct.unpack(">HHH", dados[8:14])
    if divisao & 0x8000:
        fps = 256 - (divisao >> 8)
        seg_por_tick_fixo = 1.0 / (fps * (divisao & 0xFF))
        tpb = None
    else:
        tpb = divisao
        seg_por_tick_fixo = None

    eventos = []  # (tick, ordem, tipo, canal, a, b)
    pos = 8 + tam
    ordem = 0
    for _ in range(ntracks):
        if dados[pos:pos + 4] != b"MTrk":
            break
        tam_t = struct.unpack(">I", dados[pos + 4:pos + 8])[0]
        i, fim = pos + 8, pos + 8 + tam_t
        pos = fim
        tick, status = 0, 0
        while i < fim:
            delta, i = _ler_vlq(dados, i)
            tick += delta
            b = dados[i]
            if b == 0xFF:  # meta evento
                tipo = dados[i + 1]
                comp, i = _ler_vlq(dados, i + 2)
                if tipo == 0x51 and comp == 3:
                    tempo = int.from_bytes(dados[i:i + 3], "big")
                    eventos.append((tick, ordem, "tempo", 0, tempo, 0))
                i += comp
                if tipo == 0x2F:
                    break
            elif b in (0xF0, 0xF7):  # sysex
                comp, i = _ler_vlq(dados, i + 1)
                i += comp
            else:
                if b & 0x80:
                    status = b
                    i += 1
                tipo_msg, canal = status & 0xF0, status & 0x0F
                if tipo_msg in (0xC0, 0xD0):
                    a, bb = dados[i], 0
                    i += 1
                else:
                    a, bb = dados[i], dados[i + 1]
                    i += 2
                if tipo_msg == 0x90 and bb > 0:
                    eventos.append((tick, ordem, "on", canal, a, bb))
                elif tipo_msg == 0x80 or (tipo_msg == 0x90 and bb == 0):
                    eventos.append((tick, ordem, "off", canal, a, 0))
                elif tipo_msg == 0xB0 and a == 64:
                    eventos.append((tick, ordem, "pedal", canal, bb, 0))
            ordem += 1

    eventos.sort(key=lambda e: (e[0], e[1]))
    tempo, ultimo_tick, seg = 500000, 0, 0.0
    abertas, pedal, presas, notas = {}, {}, {}, []
    for tick, _, tipo, canal, a, b in eventos:
        if seg_por_tick_fixo:
            seg = tick * seg_por_tick_fixo
        else:
            seg += (tick - ultimo_tick) * tempo / 1e6 / tpb
        ultimo_tick = tick
        if tipo == "tempo":
            tempo = a
        elif canal == 9:  # canal 10 = bateria, ignora
            continue
        elif tipo == "on":
            abertas.setdefault((canal, a), []).append((seg, b))
        elif tipo == "off":
            lista = abertas.get((canal, a))
            if lista:
                ini, vel = lista.pop(0)
                if pedal.get(canal):
                    presas.setdefault(canal, []).append((ini, a, vel))
                else:
                    notas.append((ini, seg, a, vel, None))
        elif tipo == "pedal":
            baixo = a >= 64
            if not baixo and pedal.get(canal):
                for ini, nota, vel in presas.pop(canal, []):
                    notas.append((ini, seg, nota, vel, None))
            pedal[canal] = baixo
    for (canal, nota), lista in abertas.items():
        for ini, vel in lista:
            notas.append((ini, seg, nota, vel, None))
    for canal, lista in presas.items():
        for ini, nota, vel in lista:
            notas.append((ini, seg, nota, vel, None))
    notas = [n for n in notas if n[1] > n[0]]
    if not notas:
        raise ValueError("O arquivo MIDI não tem notas.")
    return Musica(notas, os.path.splitext(os.path.basename(caminho))[0])


def _vlq(valor):
    saida = [valor & 0x7F]
    valor >>= 7
    while valor:
        saida.append((valor & 0x7F) | 0x80)
        valor >>= 7
    return bytes(reversed(saida))


def exportar_midi(musica, caminho):
    tpb = 480  # 120 BPM -> 960 ticks por segundo
    instr = next((n[4] for n in musica.notas if n[4]), PIANO_REAL)
    trilha = bytearray()
    trilha += b"\x00\xFF\x51\x03" + (500000).to_bytes(3, "big")
    trilha += b"\x00" + bytes([0xC0, PROGRAMA_GM.get(instr, 0)])
    evs = []
    for ini, fim, midi, vel, _ in musica.notas:
        m = max(0, min(127, midi))
        evs.append((int(round(ini * 960)), 1, 0x90, m, max(1, min(127, vel))))
        evs.append((int(round(fim * 960)), 0, 0x80, m, 0))
    evs.sort()
    ultimo = 0
    for tick, _, st, m, v in evs:
        trilha += _vlq(tick - ultimo) + bytes([st, m, v])
        ultimo = tick
    trilha += b"\x00\xFF\x2F\x00"
    with open(caminho, "wb") as f:
        f.write(b"MThd" + struct.pack(">IHHH", 6, 0, 1, tpb))
        f.write(b"MTrk" + struct.pack(">I", len(trilha)) + trilha)


def exportar_wav(musica, caminho, cfg, progresso=None):
    rel = release_ms(cfg) / 1000
    total = int((musica.duracao + rel + 2.5) * SR)
    buf = np.zeros((total, 2), np.float32)
    cache = {}
    for k, (ini, fim, midi, vel, instr) in enumerate(musica.notas):
        if progresso and k % 20 == 0:
            progresso(k, len(musica.notas))
        if not NOTA_MIN <= midi <= NOTA_MAX:
            continue
        instr = instr or cfg["instrumento"]
        if (instr, midi) not in cache:
            cache[(instr, midi)] = renderizar_nota(instr, midi, cfg).astype(np.float32)
        som = cache[(instr, midi)]
        ligado = int((fim - ini) * SR)
        n = min(len(som), ligado + int(rel * SR))
        a = int(ini * SR)
        n = min(n, total - a)
        if n <= 0:
            continue
        env = np.ones(n, np.float32)
        if ligado < n:
            env[ligado:] = np.linspace(1, 0, n - ligado)
        buf[a:a + n] += som[:n] * env[:, None] * ganho(vel, cfg)
    pico = float(np.max(np.abs(buf))) if len(buf) else 0
    if pico > 0.99:
        buf *= 0.99 / pico
    audivel = np.nonzero(np.max(np.abs(buf), axis=1) > 1e-4)[0]
    if len(audivel):
        buf = buf[: audivel[-1] + int(0.1 * SR)]
    with wave.open(caminho, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((buf * 32767).astype("<i2").tobytes())


def musica_de_eventos(eventos, nome):
    """Converte eventos gravados (t, 'on'/'off', midi, vel, instr) em Musica."""
    abertas, notas = {}, []
    for t, tipo, midi, vel, instr in eventos:
        if tipo == "on":
            abertas.setdefault(midi, []).append((t, vel, instr))
        else:
            lista = abertas.get(midi)
            if lista:
                ini, v, ins = lista.pop(0)
                notas.append((ini, max(t, ini + 0.02), midi, v, ins))
    fim = eventos[-1][0] if eventos else 0
    for midi, lista in abertas.items():
        for ini, v, ins in lista:
            notas.append((ini, max(fim, ini + 0.02), midi, v, ins))
    return Musica(notas, nome)


# =============================================================================
# Áudio em tempo real
# =============================================================================
class Audio:
    def __init__(self, cfg):
        self.cfg = cfg
        self.sons = {}
        self.vozes = {}  # chave -> (canal, som)

    def iniciar(self):
        """Inicia o áudio no dispositivo escolhido. Retorna False se precisou usar o padrão."""
        pygame.mixer.quit()
        ok = True
        saida = self.cfg.get("saida")
        try:
            if saida:
                pygame.mixer.init(SR, -16, 2, self.cfg["buffer"], devicename=saida)
            else:
                pygame.mixer.init(SR, -16, 2, self.cfg["buffer"])
        except Exception:
            ok = False
            pygame.mixer.quit()
            pygame.mixer.init(SR, -16, 2, self.cfg["buffer"])
        pygame.mixer.set_num_channels(256)
        self.vozes.clear()
        return ok

    def gerar(self, progresso):
        self.sons = {}
        nch = pygame.mixer.get_init()[2]
        notas = list(range(NOTA_MIN, NOTA_MAX + 1))
        prontos = ler_cache(self.cfg)  # notas já geradas antes com os mesmos ajustes
        if prontos is None:
            prontos = []
            for i, midi in enumerate(notas):
                est = renderizar_nota(self.cfg["instrumento"], midi, self.cfg)
                prontos.append(np.clip(est * 32767, -32768, 32767).astype(np.int16))
                progresso(i + 1, len(notas))
            salvar_cache(self.cfg, prontos)
        for i, midi in enumerate(notas):
            pcm = prontos[i]
            if nch == 1:
                pcm = pcm.mean(axis=1).astype(np.int16)
            elif nch > 2:
                pcm = np.tile(pcm, (1, nch // 2 + 1))[:, :nch]
            self.sons[midi] = pygame.sndarray.make_sound(np.ascontiguousarray(pcm))

    def note_on(self, chave, midi, vel=100):
        self.note_off(chave, 30)
        som = self.sons.get(midi)
        if som is None:
            return
        canal = pygame.mixer.find_channel(True)
        if canal is None:
            return
        canal.set_volume(ganho(vel, self.cfg))
        canal.play(som)
        self.vozes[chave] = (canal, som)

    def note_off(self, chave, ms=None):
        canal, som = self.vozes.pop(chave, (None, None))
        if canal is not None and canal.get_sound() is som:
            canal.fadeout(release_ms(self.cfg) if ms is None else ms)

    def parar_tudo(self):
        pygame.mixer.stop()
        self.vozes.clear()


# =============================================================================
# MIDI Player e Modo Aprender
# =============================================================================
class Player:
    def __init__(self, musica, audio):
        self.m = musica
        self.audio = audio
        self.pos = -0.3
        self.i = 0
        self.ativos = []
        self.tocando = True
        self.fim = False

    def update(self, dt, vel):
        if not self.tocando:
            return
        self.pos += dt * vel
        notas = self.m.notas
        while self.i < len(notas) and notas[self.i][0] <= self.pos:
            _, fim, midi, v, _ = notas[self.i]
            if fim > self.pos:
                self.audio.note_on(("p", self.i), midi, v)
                self.ativos.append(self.i)
            self.i += 1
        resto = []
        for k in self.ativos:
            if notas[k][1] <= self.pos:
                self.audio.note_off(("p", k))
            else:
                resto.append(k)
        self.ativos = resto
        if self.i >= len(notas) and not self.ativos:
            self.tocando = False
            self.fim = True

    def silenciar(self):
        for k in self.ativos:
            self.audio.note_off(("p", k), 80)
        self.ativos = []

    def alternar(self):
        if self.fim:  # terminou: recomeça do início
            self.pos, self.i, self.fim = -0.3, 0, False
            self.tocando = True
        else:
            self.tocando = not self.tocando
            if not self.tocando:
                self.silenciar()

    def teclas_ativas(self):
        return {dobrar(self.m.notas[k][2]) for k in self.ativos}


class Aprender:
    def __init__(self, musica):
        self.m = musica
        self.acordes = []  # lista de (tempo, [índices das notas])
        self.acorde_de = {}
        for k, n in enumerate(musica.notas):
            if self.acordes and n[0] - self.acordes[-1][0] < 0.05:
                self.acordes[-1][1].append(k)
            else:
                self.acordes.append((n[0], [k]))
            self.acorde_de[k] = len(self.acordes) - 1
        self.i = 0
        self.pos = self.acordes[0][0] - JANELA
        self.feitos = set()
        self.acertos = self.erros = self.pontos = self.combo = 0
        self.fim = False

    def alvo(self, transpose, indice=None):
        indice = self.i if indice is None else indice
        if indice >= len(self.acordes):
            return set()
        return {dobrar(self.m.notas[k][2] - transpose) for k in self.acordes[indice][1]}

    def update(self, dt, vel):
        if not self.fim:
            alvo_t = self.acordes[self.i][0]
            self.pos = min(alvo_t, self.pos + dt * vel)  # para e espera no acorde

    def tecla(self, tecla_midi, transpose):
        if self.fim:
            return
        alvo = self.alvo(transpose)
        if tecla_midi in alvo:
            if tecla_midi not in self.feitos:
                self.feitos.add(tecla_midi)
                self.acertos += 1
                self.combo += 1
                self.pontos += 10 * min(10, 1 + self.combo // 5)
            if self.feitos >= alvo:
                self.pos = max(self.pos, self.acordes[self.i][0])
                self.i += 1
                self.feitos = set()
                if self.i >= len(self.acordes):
                    self.fim = True
        else:
            self.erros += 1
            self.combo = 0

    def precisao(self):
        total = self.acertos + self.erros
        return 100.0 * self.acertos / total if total else 100.0


# =============================================================================
# Interface
# =============================================================================
class Botao:
    def __init__(self, rect, texto, acao, ativo=None, cor_ativa=(200, 70, 70)):
        self.rect = pygame.Rect(rect)
        self.texto = texto
        self.acao = acao
        self.ativo = ativo
        self.cor_ativa = cor_ativa

    def desenhar(self, tela, fonte, mouse):
        if self.ativo and self.ativo():
            cor = self.cor_ativa
        else:
            cor = COR_BOTAO_HOVER if self.rect.collidepoint(mouse) else COR_BOTAO
        pygame.draw.rect(tela, cor, self.rect, border_radius=6)
        texto = self.texto() if callable(self.texto) else self.texto
        s = fonte.render(texto, True, COR_TEXTO)
        tela.blit(s, s.get_rect(center=self.rect.center))


def montar_teclado():
    teclas = []
    midi = TECLA_MIN
    for i, c in enumerate(TECLAS_BRANCAS):
        teclas.append(dict(midi=midi, preta=False, base=c, shift=False, rotulo=c, branca_idx=i))
        semitom = midi % 12
        if semitom in (0, 2, 5, 7, 9) and i < len(TECLAS_BRANCAS) - 1:
            teclas.append(dict(midi=midi + 1, preta=True, base=c, shift=True,
                               rotulo=SHIFT_US.get(c, c.upper()), branca_idx=i))
        midi += 1 if semitom in (4, 11) else 2
    for tk in teclas:
        if tk["preta"]:
            x = MARGEM + (tk["branca_idx"] + 1) * LB - LP // 2
            tk["rect"] = pygame.Rect(x, TOPO, LP, AP)
        else:
            tk["rect"] = pygame.Rect(MARGEM + tk["branca_idx"] * LB, TOPO, LB, AB)
    return teclas


def dialogo_arquivo(salvar, titulo, tipos, nome=""):
    import tkinter
    from tkinter import filedialog
    raiz = tkinter.Tk()
    raiz.withdraw()
    raiz.attributes("-topmost", True)
    try:
        os.makedirs(PASTA_GRAVACOES, exist_ok=True)
        if salvar:
            caminho = filedialog.asksaveasfilename(
                parent=raiz, title=titulo, filetypes=tipos, initialdir=PASTA_GRAVACOES,
                initialfile=nome, defaultextension=tipos[0][1][1:])
        else:
            caminho = filedialog.askopenfilename(parent=raiz, title=titulo, filetypes=tipos,
                                                 initialdir=PASTA_GRAVACOES)
    finally:
        raiz.destroy()
    return caminho or None


class App:
    def __init__(self):
        self.cfg = carregar_config()
        pygame.init()
        self.audio = Audio(self.cfg)
        self.tela = pygame.display.set_mode((LARGURA, ALTURA))
        pygame.display.set_caption("Piano Virtual")
        self.f_titulo = pygame.font.SysFont("arial", 20, bold=True)
        self.f_media = pygame.font.SysFont("arial", 16, bold=True)
        self.f_btn = pygame.font.SysFont("arial", 13, bold=True)
        self.f_tecla = pygame.font.SysFont("arial", 14, bold=True)
        self.f_peq = pygame.font.SysFont("arial", 11, bold=True)
        self.f_grande = pygame.font.SysFont("arial", 30, bold=True)

        self.teclas = montar_teclado()
        self.mapa = {(tk["base"], tk["shift"]): tk for tk in self.teclas}
        self.por_midi = {tk["midi"]: tk for tk in self.teclas}
        self.pretas = [tk for tk in self.teclas if tk["preta"]]
        self.brancas = [tk for tk in self.teclas if not tk["preta"]]

        self.pressionadas = {}  # tecla física -> tecla do piano
        self.soando = {}        # tecla do piano (midi) -> nota real tocando
        self.pendentes = set()  # soltas com sustain ligado
        self.sustain = False
        self.transpose = 0
        self.mostrar_notas = False
        self.tecla_mouse = None

        self.gravando = False
        self.eventos = []
        self.t0 = 0.0
        self.ultima_gravacao = None

        self.musica = None
        self.modo = "livre"  # livre | player | aprender
        self.player = None
        self.aprender = None
        self.vel_idx = 2

        self.config_aberta = False
        self.cfg_mudou = False
        self.msg, self.msg_ate = "", 0.0
        self.rodando = True
        self.saidas = []

        self.iniciar_audio()
        self.criar_botoes()
        self.carregar_banco()

    # ---------------------------------------------------------------- botões
    def criar_botoes(self):
        y, h = 54, 30
        x = MARGEM
        self.botoes = []

        def add(larg, texto, acao, ativo=None, cor=(200, 70, 70), espaco=6):
            nonlocal x
            self.botoes.append(Botao((x, y, larg, h), texto, acao, ativo, cor))
            x += larg + espaco

        add(150, lambda: "Parar gravação F2" if self.gravando else "Gravar F2",
            self.alternar_gravacao, lambda: self.gravando)
        add(90, "Ouvir F3", self.ouvir_gravacao)
        add(100, "Salvar MIDI", self.salvar_midi)
        add(100, "Salvar WAV", self.salvar_wav, espaco=20)
        add(115, "Abrir MIDI F4", self.abrir_midi)
        add(120, lambda: "Pause F5" if self.modo == "player" and self.player.tocando else "Play F5",
            self.play_pause, lambda: self.modo == "player" and self.player.tocando, (90, 120, 200))
        add(85, "Parar F6", self.parar_musica)
        add(110, lambda: f"Vel {VELOCIDADES[self.vel_idx]}x (Tab)", self.mudar_velocidade)
        add(110, "Aprender F7", self.iniciar_aprender, lambda: self.modo == "aprender",
            (50, 150, 80), espaco=20)
        add(105, "Config F10", self.alternar_config, lambda: self.config_aberta, (90, 120, 200))

        self.btn_instr = [Botao((560, 12, 26, 26), "<", lambda: self.mudar_instrumento(-1)),
                          Botao((744, 12, 26, 26), ">", lambda: self.mudar_instrumento(+1))]
        self.botoes += self.btn_instr

        # Painel de configurações
        pw, ph = 620, 390
        self.painel = pygame.Rect((LARGURA - pw) // 2, ROLL_Y + 10, pw, ph)
        self.linhas_cfg = [
            ("Volume", lambda: f"{self.cfg['volume']}%", lambda d: self.ajustar("volume", 10 * d, 0, 100, False)),
            ("Reverb", lambda: f"{self.cfg['reverb']}%", lambda d: self.ajustar("reverb", 10 * d, 0, 100, True)),
            ("Chorus", lambda: f"{self.cfg['chorus']}%", lambda d: self.ajustar("chorus", 10 * d, 0, 100, True)),
            ("Sustain", lambda: f"{self.cfg['sustain']}%", lambda d: self.ajustar("sustain", 25 * d, 50, 200, True)),
            ("Latência", lambda: f"{self.cfg['buffer']} ({self.cfg['buffer'] / SR * 1000:.0f} ms)",
             self.ajustar_buffer),
            ("Saída de áudio", self.texto_saida, self.ajustar_saida),
        ]
        self.botoes_cfg = []
        for i, (_, _, acao) in enumerate(self.linhas_cfg):
            ly = self.painel.y + 60 + i * 44
            self.botoes_cfg.append(Botao((self.painel.x + 200, ly, 34, 30), "-", lambda a=acao: a(-1)))
            self.botoes_cfg.append(Botao((self.painel.right - 54, ly, 34, 30), "+", lambda a=acao: a(+1)))
        self.botoes_cfg.append(Botao((self.painel.centerx - 90, self.painel.bottom - 50, 180, 34),
                                     "Aplicar e fechar", self.fechar_config))

    # ---------------------------------------------------------------- utilidades
    def avisar_tela(self, texto, seg=4.0):
        self.msg, self.msg_ate = texto, time.time() + seg

    def progresso(self, texto, i, n):
        pygame.event.pump()
        self.tela.fill(COR_FUNDO)
        s = self.f_titulo.render(texto, True, COR_TEXTO)
        self.tela.blit(s, s.get_rect(center=(LARGURA // 2, ALTURA // 2 - 30)))
        barra = pygame.Rect(LARGURA // 2 - 250, ALTURA // 2, 500, 20)
        pygame.draw.rect(self.tela, COR_BOTAO, barra, border_radius=8)
        cheio = barra.copy()
        cheio.width = max(1, int(barra.width * i / max(1, n)))
        pygame.draw.rect(self.tela, COR_USUARIO_B, cheio, border_radius=8)
        pygame.display.flip()

    def carregar_banco(self):
        self.audio.parar_tudo()
        self.soando.clear()
        if self.player:
            self.player.ativos = []
        nome = self.cfg["instrumento"]
        if existe_cache(self.cfg):
            self.progresso(f"Carregando {nome}...", 1, 1)
        elif nome == PIANO_REAL:
            try:
                baixar_samples(lambda i, n: self.progresso(
                    "Baixando o piano Yamaha C5 (só na primeira vez)...", i, n))
                carregar_samples(lambda i, n: self.progresso("Lendo as gravações do piano...", i, n))
            except Exception as e:
                _SAMPLES.clear()
                self.cfg["instrumento"] = nome = "Piano Sintetizado"
                self.avisar_tela(f"Não consegui baixar o piano real ({e}). "
                                 "Usando o sintetizado. Verifique a internet e escolha "
                                 "Piano Yamaha C5 de novo (F9).", 10)
        self.audio.gerar(lambda i, n: self.progresso(f"Carregando {nome}...", i, n))

    def agora(self):
        return time.perf_counter() - self.t0

    def ativas(self):
        s = {tk["midi"] for tk in self.pressionadas.values()}
        if self.tecla_mouse:
            s.add(self.tecla_mouse["midi"])
        return s

    def soltar_todas(self):
        for tk in list(self.pressionadas.values()):
            self.soltar(tk)
        self.pressionadas.clear()
        if self.tecla_mouse:
            self.soltar(self.tecla_mouse)
            self.tecla_mouse = None

    # ---------------------------------------------------------------- tocar
    def tocar(self, tk):
        if tk["midi"] in self.soando:
            self.parar_som(tk)
        midi = tk["midi"] + self.transpose
        self.audio.note_on(("u", tk["midi"]), midi, 100)
        self.soando[tk["midi"]] = midi
        self.pendentes.discard(tk["midi"])
        if self.gravando:
            self.eventos.append((self.agora(), "on", midi, 100, self.cfg["instrumento"]))
        if self.modo == "aprender":
            self.aprender.tecla(tk["midi"], self.transpose)

    def parar_som(self, tk):
        midi = self.soando.pop(tk["midi"], None)
        if midi is None:
            return
        self.audio.note_off(("u", tk["midi"]))
        if self.gravando:
            self.eventos.append((self.agora(), "off", midi, 0, None))

    def soltar(self, tk):
        if self.sustain:
            self.pendentes.add(tk["midi"])
        else:
            self.parar_som(tk)

    def alternar_sustain(self):
        self.sustain = not self.sustain
        if not self.sustain:
            segurando = self.ativas()
            for tk in self.teclas:
                if tk["midi"] in self.pendentes and tk["midi"] not in segurando:
                    self.parar_som(tk)
            self.pendentes.clear()

    def tecla_no_ponto(self, pos):
        for tk in self.pretas:
            if tk["rect"].collidepoint(pos):
                return tk
        for tk in self.brancas:
            if tk["rect"].collidepoint(pos):
                return tk
        return None

    # ---------------------------------------------------------------- gravador
    def alternar_gravacao(self):
        if not self.gravando:
            self.gravando = True
            self.eventos = []
            self.t0 = time.perf_counter()
            self.avisar_tela("Gravando... toque à vontade. F2 para parar.")
            return
        for midi in self.soando.values():
            self.eventos.append((self.agora(), "off", midi, 0, None))
        self.gravando = False
        if not any(e[1] == "on" for e in self.eventos):
            self.avisar_tela("Nada foi gravado.")
            return
        nome = time.strftime("Gravação %Y-%m-%d %H-%M-%S")
        self.ultima_gravacao = musica_de_eventos(self.eventos, nome)
        try:
            os.makedirs(PASTA_GRAVACOES, exist_ok=True)
            exportar_midi(self.ultima_gravacao, os.path.join(PASTA_GRAVACOES, nome + ".mid"))
            self.avisar_tela(f"Salva em Documentos\\Piano Virtual\\Gravações\\{nome}.mid  (F3 para ouvir)", 6)
        except Exception as e:
            self.avisar_tela(f"Gravação feita, mas não consegui salvar: {e}", 6)

    def ouvir_gravacao(self):
        if self.gravando:
            self.alternar_gravacao()
        if not self.ultima_gravacao:
            self.avisar_tela("Nenhuma gravação ainda. Aperte F2 para gravar.")
            return
        self.tocar_musica(self.ultima_gravacao)

    def salvar_midi(self):
        if not self.ultima_gravacao:
            self.avisar_tela("Nenhuma gravação para salvar. Aperte F2 para gravar.")
            return
        self.soltar_todas()
        caminho = dialogo_arquivo(True, "Salvar MIDI", [("Arquivo MIDI", "*.mid")],
                                  self.ultima_gravacao.nome + ".mid")
        if caminho:
            exportar_midi(self.ultima_gravacao, caminho)
            self.avisar_tela(f"MIDI salvo: {caminho}")

    def salvar_wav(self):
        if not self.ultima_gravacao:
            self.avisar_tela("Nenhuma gravação para salvar. Aperte F2 para gravar.")
            return
        self.soltar_todas()
        caminho = dialogo_arquivo(True, "Salvar WAV", [("Áudio WAV", "*.wav")],
                                  self.ultima_gravacao.nome + ".wav")
        if caminho:
            exportar_wav(self.ultima_gravacao, caminho, self.cfg,
                         lambda i, n: self.progresso("Gerando WAV...", i, n))
            self.avisar_tela(f"WAV salvo: {caminho}")

    # ---------------------------------------------------------------- player / aprender
    def encerrar_modo(self):
        if self.player:
            self.player.silenciar()
        self.player = None
        self.aprender = None
        self.modo = "livre"

    def tocar_musica(self, musica):
        self.encerrar_modo()
        self.musica = musica
        self.player = Player(musica, self.audio)
        self.modo = "player"

    def abrir_midi(self):
        self.soltar_todas()
        caminho = dialogo_arquivo(False, "Abrir MIDI", [("Arquivo MIDI", "*.mid *.midi"), ("Todos", "*.*")])
        if not caminho:
            return None
        try:
            musica = importar_midi(caminho)
        except Exception as e:
            self.avisar_tela(f"Não consegui abrir o MIDI: {e}", 6)
            return None
        self.tocar_musica(musica)
        self.avisar_tela(f"Tocando: {musica.nome}  (F7 para aprender esta música)")
        return musica

    def play_pause(self):
        if self.modo == "player":
            self.player.alternar()
        elif self.musica:
            self.tocar_musica(self.musica)
        else:
            self.abrir_midi()

    def parar_musica(self):
        self.encerrar_modo()

    def mudar_velocidade(self):
        self.vel_idx = (self.vel_idx + 1) % len(VELOCIDADES)

    def iniciar_aprender(self):
        if self.modo == "aprender":
            self.encerrar_modo()
            return
        musica = self.musica or self.abrir_midi()
        if not musica:
            return
        self.encerrar_modo()
        self.musica = musica
        self.aprender = Aprender(musica)
        self.modo = "aprender"
        self.avisar_tela("Toque as teclas VERDES. A música espera você. Tab = velocidade.", 6)

    # ---------------------------------------------------------------- instrumento / config
    def mudar_instrumento(self, d):
        i = (INSTRUMENTOS.index(self.cfg["instrumento"]) + d) % len(INSTRUMENTOS)
        self.cfg["instrumento"] = INSTRUMENTOS[i]
        salvar_config(self.cfg)
        self.soltar_todas()
        self.carregar_banco()

    def alternar_config(self):
        if self.config_aberta:
            self.fechar_config()
        else:
            self.abrir_config()

    def ajustar(self, chave, delta, minimo, maximo, regenera):
        novo = max(minimo, min(maximo, self.cfg[chave] + delta))
        if novo != self.cfg[chave]:
            self.cfg[chave] = novo
            self.cfg_mudou = self.cfg_mudou or regenera
            salvar_config(self.cfg)

    def ajustar_buffer(self, d):
        i = max(0, min(len(BUFFERS) - 1, BUFFERS.index(self.cfg["buffer"]) + d))
        if BUFFERS[i] != self.cfg["buffer"]:
            self.cfg["buffer"] = BUFFERS[i]
            self.cfg_mudou = True
            salvar_config(self.cfg)

    def ajustar_saida(self, d):
        opcoes = [None] + self.saidas  # None = padrão do Windows
        atual = self.cfg.get("saida")
        i = opcoes.index(atual) if atual in opcoes else 0
        i = (i + d) % len(opcoes)
        if opcoes[i] != atual:
            self.cfg["saida"] = opcoes[i]
            self.cfg_mudou = True
            salvar_config(self.cfg)

    def texto_saida(self):
        nome = self.cfg.get("saida") or "Padrão do Windows"
        return nome if len(nome) <= 40 else nome[:38] + "…"

    def iniciar_audio(self):
        if not self.audio.iniciar():
            self.avisar_tela(f"Não consegui abrir a saída \"{self.cfg['saida']}\". "
                             "Usando a saída padrão do Windows.", 8)
        self._audio_atual = (self.cfg["buffer"], self.cfg.get("saida"))

    def abrir_config(self):
        self.saidas = listar_saidas()
        self.config_aberta = True

    def fechar_config(self):
        self.config_aberta = False
        if self.cfg_mudou:
            self.cfg_mudou = False
            self.soltar_todas()
            if self.player:
                self.player.silenciar()
            if self._audio_atual != (self.cfg["buffer"], self.cfg.get("saida")):
                self.iniciar_audio()  # latência ou saída nova exigem reiniciar o áudio
            self.carregar_banco()

    # ---------------------------------------------------------------- eventos
    def tratar_evento(self, ev):
        if ev.type == pygame.QUIT:
            self.rodando = False

        elif ev.type == pygame.KEYDOWN:
            k = ev.key
            if k == pygame.K_ESCAPE:
                if self.config_aberta:
                    self.fechar_config()
                else:
                    self.rodando = False
            elif k == pygame.K_SPACE:
                self.alternar_sustain()
            elif k == pygame.K_RIGHT:
                self.transpose = min(TRANSPOSE_MAX, self.transpose + 1)
            elif k == pygame.K_LEFT:
                self.transpose = max(-TRANSPOSE_MAX, self.transpose - 1)
            elif k == pygame.K_UP:
                self.ajustar("volume", 10, 0, 100, False)
            elif k == pygame.K_DOWN:
                self.ajustar("volume", -10, 0, 100, False)
            elif k == pygame.K_TAB:
                self.mudar_velocidade()
            elif k == pygame.K_F1:
                self.mostrar_notas = not self.mostrar_notas
            elif k == pygame.K_F2:
                self.alternar_gravacao()
            elif k == pygame.K_F3:
                self.ouvir_gravacao()
            elif k == pygame.K_F4:
                self.abrir_midi()
            elif k == pygame.K_F5:
                self.play_pause()
            elif k == pygame.K_F6:
                self.parar_musica()
            elif k == pygame.K_F7:
                self.iniciar_aprender()
            elif k == pygame.K_F8:
                self.mudar_instrumento(-1)
            elif k == pygame.K_F9:
                self.mudar_instrumento(+1)
            elif k == pygame.K_F10:
                self.alternar_config()
            elif k not in self.pressionadas and 0 < k < 0x110000:
                shift = bool(ev.mod & pygame.KMOD_SHIFT)
                tk = self.mapa.get((chr(k).lower(), shift))
                if tk:
                    self.pressionadas[k] = tk
                    self.tocar(tk)

        elif ev.type == pygame.KEYUP:
            if ev.key in self.pressionadas:
                self.soltar(self.pressionadas.pop(ev.key))

        elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
            if self.config_aberta:
                for b in self.botoes_cfg:
                    if b.rect.collidepoint(ev.pos):
                        b.acao()
                        return
                if self.painel.collidepoint(ev.pos):
                    return
            for b in self.botoes:
                if b.rect.collidepoint(ev.pos):
                    b.acao()
                    return
            self.tecla_mouse = self.tecla_no_ponto(ev.pos)
            if self.tecla_mouse:
                self.tocar(self.tecla_mouse)

        elif ev.type == pygame.MOUSEMOTION and ev.buttons[0] and self.tecla_mouse:
            nova = self.tecla_no_ponto(ev.pos)
            if nova is not self.tecla_mouse:
                self.soltar(self.tecla_mouse)
                self.tecla_mouse = nova
                if nova:
                    self.tocar(nova)

        elif ev.type == pygame.MOUSEBUTTONUP and ev.button == 1:
            if self.tecla_mouse:
                self.soltar(self.tecla_mouse)
            self.tecla_mouse = None

    # ---------------------------------------------------------------- desenho
    def desenhar_topo(self, mouse):
        t = self.tela
        t.blit(self.f_titulo.render("Piano Virtual", True, COR_TEXTO), (MARGEM, 14))
        cor = (90, 220, 120) if self.sustain else COR_TEXTO2
        t.blit(self.f_media.render(f"Sustain: {'ON' if self.sustain else 'OFF'}", True, cor), (190, 16))
        cor = (255, 200, 80) if self.transpose else COR_TEXTO2
        t.blit(self.f_media.render(f"Transpose: {self.transpose:+d}", True, cor), (330, 16))
        s = self.f_media.render(self.cfg["instrumento"], True, COR_TEXTO)
        t.blit(s, s.get_rect(center=(665, 25)))
        t.blit(self.f_media.render(f"Volume: {self.cfg['volume']}%", True, COR_TEXTO2), (790, 16))
        if self.gravando:
            if int(time.time() * 2) % 2:
                pygame.draw.circle(t, (230, 60, 60), (950, 25), 8)
            t.blit(self.f_media.render(f"GRAVANDO {tempo_fmt(self.agora())}", True, (240, 90, 90)), (965, 16))
        for b in self.botoes:
            b.desenhar(t, self.f_btn, mouse)

    def desenhar_roll(self):
        t = self.tela
        area = pygame.Rect(MARGEM, ROLL_Y, LARGURA - 2 * MARGEM, ROLL_H)
        pygame.draw.rect(t, COR_PAINEL, area, border_radius=6)
        for tk in self.brancas:
            if tk["midi"] % 12 == 0:
                x = tk["rect"].x
                pygame.draw.line(t, (40, 43, 52), (x, ROLL_Y + 4), (x, ROLL_Y + ROLL_H - 4))

        if self.modo == "player":
            m, pos = self.player.m, self.player.pos
            mapear = dobrar
        elif self.modo == "aprender":
            m, pos = self.aprender.m, self.aprender.pos
            mapear = lambda mi: dobrar(mi - self.transpose)
        else:
            m = None
            dica = ("Toque com o teclado ou o mouse.   F2 grava   F4 abre um MIDI   "
                    "F7 modo aprender   F10 configurações")
            s = self.f_media.render(dica, True, (90, 95, 110))
            t.blit(s, s.get_rect(center=area.center))
            if self.cfg["instrumento"] == PIANO_REAL:
                s = self.f_peq.render("Som: Salamander Grand Piano (Yamaha C5) por Alexander Holm, "
                                      "licença CC-BY 3.0", True, (80, 85, 100))
                t.blit(s, s.get_rect(midbottom=(area.centerx, area.bottom - 8)))

        if m:
            t.set_clip(area)
            lo = bisect.bisect_left(m.inicios, pos - m.maxdur - 0.1)
            hi = bisect.bisect_right(m.inicios, pos + JANELA)
            acorde_atual = self.aprender.i if self.modo == "aprender" else -1
            for k in range(lo, hi):
                ini, fim, mi, _, _ = m.notas[k]
                if fim < pos:
                    continue
                tk = self.por_midi.get(mapear(mi))
                if not tk:
                    continue
                y_base = TOPO - (ini - pos) / JANELA * ROLL_H
                y_topo = TOPO - (fim - pos) / JANELA * ROLL_H
                r = pygame.Rect(tk["rect"].x + 2, int(y_topo), tk["rect"].w - 4, max(5, int(y_base - y_topo)))
                if self.modo == "aprender":
                    ac = self.aprender.acorde_de[k]
                    if ac < acorde_atual:
                        cor = (70, 75, 85)
                    elif ac == acorde_atual:
                        cor = COR_ALVO_P if tk["preta"] else COR_ALVO_B
                    else:
                        cor = (200, 170, 60) if tk["preta"] else (240, 210, 100)
                else:
                    cor = COR_PLAYER_P if tk["preta"] else COR_PLAYER_B
                pygame.draw.rect(t, cor, r, border_radius=4)
            t.set_clip(None)

            if self.modo == "player":
                p = self.player
                estado = "Fim" if p.fim else ("Tocando" if p.tocando else "Pausado")
                info = (f"{estado}: {m.nome}   {tempo_fmt(p.pos)} / {tempo_fmt(m.duracao)}   "
                        f"{VELOCIDADES[self.vel_idx]}x")
                t.blit(self.f_btn.render(info, True, COR_TEXTO), (area.x + 10, area.y + 8))
                barra = pygame.Rect(area.x + 10, area.bottom - 12, area.w - 20, 5)
                pygame.draw.rect(t, (50, 54, 65), barra)
                barra.width = int(barra.width * min(1, max(0, p.pos) / max(0.01, m.duracao)))
                pygame.draw.rect(t, COR_PLAYER_B, barra)
            else:
                a = self.aprender
                info = (f"Aprendendo: {m.nome}   Pontos: {a.pontos}   Acertos: {a.acertos}   "
                        f"Erros: {a.erros}   Precisão: {a.precisao():.0f}%   Combo: {a.combo}   "
                        f"{VELOCIDADES[self.vel_idx]}x")
                t.blit(self.f_btn.render(info, True, COR_TEXTO), (area.x + 10, area.y + 8))
                barra = pygame.Rect(area.x + 10, area.bottom - 12, area.w - 20, 5)
                pygame.draw.rect(t, (50, 54, 65), barra)
                barra.width = int(barra.width * a.i / len(a.acordes))
                pygame.draw.rect(t, COR_ALVO_B, barra)
                if a.fim:
                    caixa = pygame.Rect(0, 0, 520, 120)
                    caixa.center = area.center
                    pygame.draw.rect(t, (40, 44, 55), caixa, border_radius=10)
                    pygame.draw.rect(t, COR_ALVO_B, caixa, 2, border_radius=10)
                    s = self.f_grande.render(f"Fim!  Precisão {a.precisao():.0f}%", True, COR_TEXTO)
                    t.blit(s, s.get_rect(center=(caixa.centerx, caixa.y + 40)))
                    s = self.f_media.render(f"Pontos: {a.pontos}    F7 sai do modo aprender", True, COR_TEXTO2)
                    t.blit(s, s.get_rect(center=(caixa.centerx, caixa.y + 85)))

        if self.msg and time.time() < self.msg_ate:
            s = self.f_btn.render(self.msg, True, (255, 230, 150))
            fundo = s.get_rect(midtop=(area.centerx, area.y + 30)).inflate(20, 10)
            pygame.draw.rect(t, (50, 50, 40), fundo, border_radius=6)
            t.blit(s, s.get_rect(center=fundo.center))

    def desenhar_teclado(self):
        t = self.tela
        usuario = self.ativas()
        player = self.player.teclas_ativas() if self.modo == "player" else set()
        alvo = prox = set()
        if self.modo == "aprender" and not self.aprender.fim:
            alvo = self.aprender.alvo(self.transpose) - self.aprender.feitos
            prox = self.aprender.alvo(self.transpose, self.aprender.i + 1)

        def cor_de(tk):
            m, p = tk["midi"], tk["preta"]
            if m in usuario:
                return COR_USUARIO_P if p else COR_USUARIO_B
            if m in alvo:
                return COR_ALVO_P if p else COR_ALVO_B
            if m in player:
                return COR_PLAYER_P if p else COR_PLAYER_B
            if m in prox:
                return COR_PROX_P if p else COR_PROX_B
            return COR_PRETA if p else COR_BRANCA

        for tk in self.brancas:
            pygame.draw.rect(t, cor_de(tk), tk["rect"], border_radius=4)
            pygame.draw.rect(t, (90, 90, 90), tk["rect"], 1, border_radius=4)
            txt = nome_nota(tk["midi"] + self.transpose) if self.mostrar_notas else tk["rotulo"]
            s = (self.f_peq if self.mostrar_notas else self.f_tecla).render(txt, True, (60, 60, 60))
            t.blit(s, s.get_rect(midbottom=(tk["rect"].centerx, tk["rect"].bottom - 8)))
        for tk in self.pretas:
            pygame.draw.rect(t, cor_de(tk), tk["rect"], border_radius=3)
            txt = nome_nota(tk["midi"] + self.transpose) if self.mostrar_notas else tk["rotulo"]
            s = self.f_peq.render(txt, True, (220, 220, 220))
            t.blit(s, s.get_rect(midbottom=(tk["rect"].centerx, tk["rect"].bottom - 6)))

        ajuda = ("Espaço: sustain   ← →: transpose   ↑ ↓: volume   Tab: velocidade   "
                 "F1: rótulos   F8/F9: instrumento   Esc: sair")
        s = self.f_btn.render(ajuda, True, COR_TEXTO2)
        t.blit(s, (MARGEM, TOPO + AB + 9))

    def desenhar_config(self, mouse):
        t = self.tela
        sombra = pygame.Surface((LARGURA, ALTURA), pygame.SRCALPHA)
        sombra.fill((0, 0, 0, 140))
        t.blit(sombra, (0, 0))
        pygame.draw.rect(t, (40, 44, 55), self.painel, border_radius=12)
        pygame.draw.rect(t, (90, 120, 200), self.painel, 2, border_radius=12)
        s = self.f_titulo.render("Configurações de áudio", True, COR_TEXTO)
        t.blit(s, (self.painel.x + 20, self.painel.y + 18))
        for i, (nome, valor, _) in enumerate(self.linhas_cfg):
            ly = self.painel.y + 60 + i * 44
            t.blit(self.f_media.render(nome, True, COR_TEXTO), (self.painel.x + 24, ly + 6))
            s = self.f_media.render(valor(), True, (255, 220, 120))
            t.blit(s, s.get_rect(center=((self.painel.x + 234 + self.painel.right - 54) // 2, ly + 15)))
        for b in self.botoes_cfg:
            b.desenhar(t, self.f_media, mouse)
        if self.cfg_mudou:
            s = self.f_peq.render("Os sons serão gerados de novo ao aplicar.", True, COR_TEXTO2)
            t.blit(s, s.get_rect(center=(self.painel.centerx, self.painel.bottom - 64)))

    def desenhar(self):
        mouse = pygame.mouse.get_pos()
        self.tela.fill(COR_FUNDO)
        self.desenhar_topo(mouse)
        self.desenhar_roll()
        self.desenhar_teclado()
        if self.config_aberta:
            self.desenhar_config(mouse)
        pygame.display.flip()

    # ---------------------------------------------------------------- loop
    def rodar(self):
        relogio = pygame.time.Clock()
        while self.rodando:
            dt = relogio.tick(120) / 1000
            for ev in pygame.event.get():
                self.tratar_evento(ev)
            vel = VELOCIDADES[self.vel_idx]
            if self.modo == "player":
                self.player.update(dt, vel)
            elif self.modo == "aprender":
                self.aprender.update(dt, vel)
            self.desenhar()
        if self.gravando:
            self.alternar_gravacao()  # salva o que estava gravando antes de sair
        pygame.quit()


def main():
    App().rodar()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        try:
            pygame.quit()
        except Exception:
            pass
        mostrar_erro("Piano Virtual - ocorreu um erro")
