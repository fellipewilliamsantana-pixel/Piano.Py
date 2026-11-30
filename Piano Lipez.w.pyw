"""
Dark Piano — Player de sheets + Biblioteca + Piano Virtual, tudo numa tela
==========================================================================
ESQUERDA (player de sheets para tocar no jogo)
  MANUAL: cada toque em 0 / - / = toca o próximo passo (segurar = segura a nota).
  AUTO:   F4 toca sozinho no BPM escolhido, F8 para.
  Backspace volta 1 passo, F1 volta pro início, F2 pausa/retoma.
  Aba BIBLIOTECA: guarde suas sheets com título e toque quando quiser.
  "SOM NO PIANO": as notas da sheet também tocam no som do piano da direita.

DIREITA (Piano Virtual com som)
  Toque pelo teclado (clique no piano antes) ou pelo mouse. Tudo tem botão:
  gravar, ouvir, salvar MIDI/WAV, abrir MIDI, play, parar, velocidade, aprender,
  instrumento, sustain, transpose, rótulos, modo global e configurações de áudio.
  Alt+P liga/desliga o modo global (o piano toca mesmo com o jogo em foco).
  Som "Piano Yamaha C5": Salamander Grand Piano, de Alexander Holm (CC-BY 3.0).
  Na primeira vez instala pygame-ce e numpy sozinho (o player funciona sem eles).

Só Windows. Salve como .pyw e dê dois cliques para abrir sem o CMD.
Arquivos ao lado deste script: dark_piano_data.json (última sheet e opções),
dark_piano_biblioteca.json (biblioteca) e dark_piano_erro.txt (erros, se houver).
Gravações e ajustes do piano ficam na pasta Documentos > Piano Virtual.
"""

import json
import os
import bisect
import queue
import struct
import subprocess
import wave
import sys
import threading
import time

if sys.platform != "win32":
    print("Este programa só funciona no Windows.")
    sys.exit(1)

import ctypes
import ctypes.wintypes as wt
import tkinter as tk
from tkinter import filedialog, messagebox
import traceback

# Esconde a janela preta do cmd (caso tenha sido aberto com python.exe)
try:
    _console = ctypes.windll.kernel32.GetConsoleWindow()
    if _console:
        ctypes.windll.user32.ShowWindow(_console, 0)
except Exception:
    pass

# Sem cmd não dá pra ver erros, então eles vão pra um arquivo
ERROR_LOG = os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "dark_piano_erro.txt")


def _log_error(*exc):
    try:
        with open(ERROR_LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("\n[%Y-%m-%d %H:%M:%S]\n"))
            f.write("".join(traceback.format_exception(*exc)))
    except OSError:
        pass


sys.excepthook = _log_error
threading.excepthook = lambda a: _log_error(a.exc_type, a.exc_value, a.exc_traceback)

# ---------------------------------------------------------------- CONFIG
TRIGGERS    = ["0", "-", "="]   # teclas que tocam o próximo passo (manual)
KEY_UNDO    = "Backspace"       # volta 1 passo
KEY_RESET   = "F1"              # volta pro início
KEY_PAUSE   = "F2"              # pausa/retoma o programa
KEY_AUTO    = "F4"              # inicia/continua o auto play
KEY_STOP    = "F8"              # para o auto play (mantém a posição)
KEY_DELAY   = 0.010             # s entre Shift e a tecla nas notas pretas (aumente se o jogo errar)
BPM_DEFAULT = 120               # BPM inicial (1 passo = 1 batida)
PIPE_BEATS  = 1                 # batidas extras de pausa para cada "|"
ARP_DEFAULT = 30                # ms entre as notas de um [acorde] (0 = todas juntas)

BASE_DIR = os.path.dirname(os.path.abspath(sys.argv[0]))
DATA_FILE = os.path.join(BASE_DIR, "dark_piano_data.json")
LIB_FILE = os.path.join(BASE_DIR, "dark_piano_biblioteca.json")

# ---------------------------------------------------------------- CORES
C_BG     = "#17181B"
C_PANEL  = "#202226"
C_PANEL2 = "#2A2C31"
C_ACCENT = "#00E0B0"
C_TEXT   = "#E6E6E6"
C_MUTED  = "#7C8088"
C_WHITE  = "#D8DADF"
C_BLACK  = "#0B0C0E"
C_DARKTX = "#111111"

STATUS_COLORS = {
    "READY":      ("#0F3B33", C_ACCENT),
    "PLAYING":    ("#0F3B33", C_ACCENT),
    "AUTO ▶":     ("#0F3B33", C_ACCENT),
    "PAUSED":     ("#3B2F0F", "#E0B000"),
    "CLICK GAME": ("#3B2F0F", "#E0B000"),
    "EMPTY":      ("#3B1515", "#FF6B6B"),
    "NOT LOADED": ("#3B1515", "#FF6B6B"),
    "DONE ✓":     ("#1E2F4A", "#6CB6FF"),
}

# ---------------------------------------------------------------- VIRTUAL PIANO (61 teclas)
WHITE_KEYS = "1234567890qwertyuiopasdfghjklzxcvbnm"
BLACK_OF = {"1": "!", "2": "@", "4": "$", "5": "%", "6": "^", "8": "*", "9": "(",
            "q": "Q", "w": "W", "e": "E", "t": "T", "y": "Y", "i": "I", "o": "O", "p": "P",
            "s": "S", "d": "D", "g": "G", "h": "H", "j": "J", "l": "L", "z": "Z", "c": "C",
            "v": "V", "b": "B"}
SHIFT_BASE = {"!": "1", "@": "2", "$": "4", "%": "5", "^": "6", "*": "8", "(": "9"}

# Códigos virtuais das teclas que podem ser usadas como atalho
VK = {"Backspace": 0x08, "Tab": 0x09, "Enter": 0x0D, "Space": 0x20,
      "-": 0xBD, "=": 0xBB, ",": 0xBC, ".": 0xBE, "/": 0xBF, ";": 0xBA,
      "'": 0xDE, "[": 0xDB, "]": 0xDD, "\\": 0xDC, "`": 0xC0}
for _c in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    VK[_c] = ord(_c)
    VK[_c.lower()] = ord(_c)
for _i in range(1, 13):
    VK[f"F{_i}"] = 0x6F + _i
VK_SHIFT = 0xA0

# ---------------------------------------------------------------- WIN32
user32   = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT  = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)

WH_KEYBOARD_LL = 13
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105
LLKHF_INJECTED = 0x10
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
GA_ROOT = 2


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD)
user32.SetWindowsHookExW.restype = wt.HANDLE
user32.CallNextHookEx.argtypes = (wt.HANDLE, ctypes.c_int, wt.WPARAM, wt.LPARAM)
user32.CallNextHookEx.restype = LRESULT
user32.GetMessageW.argtypes = (ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT)
user32.GetMessageW.restype = wt.BOOL
user32.TranslateMessage.argtypes = (ctypes.POINTER(wt.MSG),)
user32.DispatchMessageW.argtypes = (ctypes.POINTER(wt.MSG),)
user32.DispatchMessageW.restype = LRESULT
user32.GetForegroundWindow.restype = wt.HWND
user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetAncestor.argtypes = (wt.HWND, wt.UINT)
user32.GetAncestor.restype = wt.HWND
user32.MapVirtualKeyW.argtypes = (wt.UINT, wt.UINT)
user32.MapVirtualKeyW.restype = wt.UINT
user32.SendInput.argtypes = (wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wt.UINT
kernel32.GetModuleHandleW.argtypes = (wt.LPCWSTR,)
kernel32.GetModuleHandleW.restype = wt.HMODULE

try:  # deixa o time.sleep preciso (1 ms) no Windows
    ctypes.WinDLL("winmm").timeBeginPeriod(1)
except Exception:
    pass


def send_key(vk, up=False):
    """Envia uma tecla por scancode (funciona melhor em jogos)."""
    scan = user32.MapVirtualKeyW(vk, 0)
    flags = KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if up else 0)
    inp = INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(ki=KEYBDINPUT(0, scan, flags, 0, 0)))
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


# ---------------------------------------------------------------- PARTITURA
def is_note(ch):
    return ch in WHITE_KEYS or ch in SHIFT_BASE or "A" <= ch <= "Z"


def note_key(ch):
    """Nota -> (código da tecla, precisa de Shift?)"""
    if ch in SHIFT_BASE:
        return ord(SHIFT_BASE[ch]), True
    if "A" <= ch <= "Z":
        return ord(ch), True
    return ord(ch.upper()), False


def parse_sheet(text):
    """Divide a partitura em passos.
    [abc] = acorde (tocado como arpejo rápido); "|" = pausa extra no passo anterior;
    espaços e outros símbolos são ignorados.
    Cada passo: n = notas, l = rótulo, s/e = posição no texto, r = pausas."""
    text = text.replace("\r", "")
    steps, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "|":
            if steps:
                steps[-1]["r"] += 1
            i += 1
            continue
        if ch == "[":
            close = text.find("]", i + 1)
            if close != -1:
                notes = ""
                for c in text[i + 1:close]:
                    if is_note(c) and c not in notes:
                        notes += c
                if notes:
                    steps.append({"n": notes, "l": f"[{notes}]", "s": i, "e": close + 1, "r": 0})
                i = close + 1
                continue
        if is_note(ch):
            steps.append({"n": ch, "l": ch, "s": i, "e": i + 1, "r": 0})
        i += 1
    return steps


def valid_steps(steps):
    try:
        return all(isinstance(s["n"], str) and s["n"] and isinstance(s["l"], str)
                   and isinstance(s["s"], int) and isinstance(s["e"], int)
                   and isinstance(s["r"], int) for s in steps)
    except (TypeError, KeyError):
        return False


# ---------------------------------------------------------------- MOTOR (thread própria)
class Engine(threading.Thread):
    """Toca as notas e controla o auto play. Recebe comandos por fila,
    então o teclado e a janela nunca travam esperando o som."""

    def __init__(self, app):
        super().__init__(daemon=True)
        self.app = app
        self.q = queue.Queue()
        self.steps = []
        self.idx = 0              # próximo passo a tocar
        self.held = {}            # gatilho segurado -> notas
        self.auto = False
        self.wait = False         # auto esperando você voltar pro jogo
        self.auto_notes = ""
        self.base = None          # relógio do auto play (sem acumular atraso)
        self.due = 0.0
        self.paused = False
        self.injected = {}        # nota -> se foi enviada ao sistema (pra soltar do mesmo jeito)

    # ---- loop principal
    def run(self):
        while True:
            timeout = max(0.0, self.due - time.perf_counter()) if self.auto else None
            try:
                cmd = self.q.get(timeout=timeout)
            except queue.Empty:
                cmd = None
            if cmd:
                if cmd[0] == "quit":
                    self.stop_auto(push=False)
                    self.release_all()
                    return
                self.handle(cmd)
            if self.auto and time.perf_counter() >= self.due:
                self.auto_tick()

    def handle(self, cmd):
        kind = cmd[0]
        if kind == "load":
            self.stop_auto(push=False)
            self.release_all()
            self.steps = cmd[1]
            self.idx = 0
            self.push()
        elif kind == "down":
            key = cmd[1]
            if self.auto or self.paused or key in self.held:   # ignora auto-repeat
                return
            if self.idx >= len(self.steps):
                self.held[key] = ""
                return
            st = self.steps[self.idx]
            self.held[key] = st["n"]
            self.idx += 1
            self.notes_down(st["n"])
            self.push()
        elif kind == "up":
            notes = self.held.pop(cmd[1], None)
            if notes:
                self.notes_up(notes)
        elif kind == "undo":
            self.stop_auto(push=False)
            self.release_all()
            self.idx = max(0, self.idx - 1)
            self.push()
        elif kind == "reset":
            self.stop_auto(push=False)
            self.release_all()
            self.idx = 0
            self.push()
        elif kind == "auto":
            self.start_auto()
        elif kind == "stop":
            self.stop_auto()
        elif kind == "pause":
            self.stop_auto(push=False)
            self.release_all()
            self.paused = not self.paused
            self.app.paused = self.paused
            self.push()

    # ---- notas
    def notes_down(self, notes):
        arp = self.app.cfg["arp"] / 1000.0
        # Com a janela do programa em foco não enviamos teclas ao sistema (iriam pra própria
        # janela); o som sai só pelo piano daqui. Fora dela, envia pro jogo como sempre.
        inject = not self.app.in_gui()
        for i, ch in enumerate(notes):
            if i and arp > 0:
                time.sleep(arp)
            vk, shift = note_key(ch)
            self.injected[ch] = inject
            if inject:
                if shift:
                    send_key(VK_SHIFT)
                    time.sleep(KEY_DELAY)
                    send_key(vk)
                    time.sleep(KEY_DELAY)
                    send_key(VK_SHIFT, up=True)
                else:
                    send_key(vk)
            self.app.piano.sheet_sound(ch, True)
            self.app.ui_q.put(("light", ch, True))

    def notes_up(self, notes):
        for ch in notes:
            if self.injected.pop(ch, True):
                send_key(note_key(ch)[0], up=True)
            self.app.piano.sheet_sound(ch, False)
            self.app.ui_q.put(("light", ch, False))

    def release_all(self):
        for notes in self.held.values():
            if notes:
                self.notes_up(notes)
        self.held.clear()
        self.release_auto()

    def release_auto(self):
        if self.auto_notes:
            self.notes_up(self.auto_notes)
        self.auto_notes = ""

    # ---- auto play
    def start_auto(self):
        if self.auto or self.paused or not self.steps:
            return
        if self.idx >= len(self.steps):     # terminou: recomeça
            self.idx = 0
        self.release_all()
        self.auto, self.wait, self.base = True, False, None
        self.due = time.perf_counter()
        self.push()

    def stop_auto(self, push=True):
        self.auto = self.wait = False
        self.release_auto()
        if push:
            self.push()

    def auto_tick(self):
        now = time.perf_counter()
        # Janela do programa em foco (ex: mudando o BPM): espera você voltar pro jogo
        # (com "SOM NO PIANO" ligado, toca aqui mesmo, sem esperar o jogo)
        if self.app.in_gui() and not self.app.sheet_sound:
            if not self.wait:
                self.release_auto()
                self.wait = True
                self.push()
            self.base = None
            self.due = now + 0.05
            return
        self.wait = False
        self.release_auto()
        if self.idx >= len(self.steps):
            self.stop_auto()
            return
        st = self.steps[self.idx]
        self.idx += 1
        self.auto_notes = st["n"]
        self.notes_down(st["n"])
        self.push()
        # 1 batida + pausas dos "|"; BPM lido a cada nota (dá pra mudar no meio da música)
        dur = 60.0 / self.app.cfg["bpm"] * (1 + st["r"] * PIPE_BEATS)
        if self.base is None:
            self.base = now
        self.base += dur
        self.due = self.base

    # ---- estado pra tela
    def push(self):
        total, done = len(self.steps), self.idx
        if self.paused:
            status = "PAUSED"
        elif self.auto and self.wait:
            status = "CLICK GAME"
        elif self.auto:
            status = "AUTO ▶"
        elif not total:
            status = "EMPTY"
        elif done == 0:
            status = "READY"
        elif done >= total:
            status = "DONE ✓"
        else:
            status = "PLAYING"
        nxt = self.steps[done] if done < total else None
        self.app.ui_q.put(("state", {
            "done": done, "total": total,
            "pct": round(done * 100 / total) if total else 0,
            "now": self.steps[done - 1]["l"] if done else "—",
            "prev": [s["l"] for s in self.steps[max(0, done - 5):max(0, done - 1)]],
            "next": [s["l"] for s in self.steps[done:done + 8]],
            "status": status,
            "sel": (nxt["s"], nxt["e"]) if nxt else None,
        }))


# ---------------------------------------------------------------- TECLADO GLOBAL
class Hook(threading.Thread):
    """Captura as teclas do sistema inteiro (low-level hook).
    Ignora as teclas que o próprio programa envia, então nunca entra em loop."""

    def __init__(self, app):
        super().__init__(daemon=True)
        self.app = app
        self.proc = HOOKPROC(self._proc)      # manter referência!
        self.trig = {VK[k] for k in TRIGGERS}
        self.vk_undo = VK[KEY_UNDO]
        self.vk_pause = VK[KEY_PAUSE]
        self.globals = {VK[KEY_RESET]: "reset", VK[KEY_AUTO]: "auto", VK[KEY_STOP]: "stop"}
        self.pause_down = False

    def run(self):
        user32.SetWindowsHookExW(WH_KEYBOARD_LL, self.proc, kernel32.GetModuleHandleW(None), 0)
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _proc(self, n_code, w_param, l_param):
        try:
            if n_code == 0:
                kb = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if not kb.flags & LLKHF_INJECTED:
                    if self.handle(kb.vkCode, w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)):
                        return 1          # bloqueia a tecla
        except Exception:
            pass
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    def handle(self, vk, down):
        q = self.app.engine.q
        alt = user32.GetAsyncKeyState(0x12) & 0x8000
        ctrl = user32.GetAsyncKeyState(0x11) & 0x8000
        if vk == 0x50 and alt and not ctrl:              # Alt+P: modo global do piano
            if down:
                self.app.ui_q.put(("piano_global",))
            return False
        in_gui = self.app.in_gui()
        piano = self.app.piano
        # Modo global: manda as teclas de nota pro piano (sem bloquear, o jogo recebe também)
        if (piano.global_on and not in_gui and not alt and not ctrl and vk not in self.trig
                and (0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A)):
            if down:
                piano.gq.put(("down", vk, bool(user32.GetAsyncKeyState(0x10) & 0x8000)))
            else:
                piano.gq.put(("up", vk))
        if vk == self.vk_pause:
            if down and not self.pause_down:
                q.put(("pause",))
            self.pause_down = down
            return True
        if self.app.paused:
            return False
        if vk in self.globals:
            if down:
                q.put((self.globals[vk],))
            return True
        if vk in self.trig:
            if not down:
                q.put(("up", vk))          # sempre solta, mesmo se trocou de janela
                return not in_gui
            if in_gui:
                return False
            q.put(("down", vk))
            return True
        if vk == self.vk_undo and not in_gui:
            if down:
                q.put(("undo",))
            return True
        return False



# =============================================================================
#  PIANO VIRTUAL — som, samples, MIDI, gravador e modo aprender
#  (do piano_virtual.pyw; a parte da tela foi refeita em tkinter mais abaixo)
# =============================================================================
import bisect
import json
import os
import struct
import subprocess
import sys
import time
import traceback
import wave
import queue
import threading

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


np = None       # carregados quando o som do piano inicia (o player não precisa deles)
pygame = None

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


def vk_para_tecla(vk):
    """Código de tecla do Windows -> caractere do mapa do piano (0-9, a-z)."""
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk).lower()
    return None


def bipe(ligado):
    """Som curto no alto-falante padrão para avisar que o modo global ligou/desligou."""
    try:
        import winsound
        threading.Thread(target=winsound.Beep, args=(1200 if ligado else 500, 90), daemon=True).start()
    except Exception:
        pass


# =============================================================================
#  PIANO VIRTUAL NA TELA (tkinter) — usa o som/MIDI/gravador/aprender acima
# =============================================================================
PK_W, PK_H = 22, 150            # tecla branca
PB_W, PB_H = 14, 92             # tecla preta
PROLL_H = 110                   # altura da área das notas caindo
PJANELA = 2.0                   # segundos de música visíveis na área das notas
KB_W = len(TECLAS_BRANCAS) * PK_W


def hexc(rgb):
    return "#%02X%02X%02X" % rgb


P_USER = (hexc(COR_USUARIO_B), hexc(COR_USUARIO_P))
P_ALVO = (hexc(COR_ALVO_B), hexc(COR_ALVO_P))
P_PLAY = (hexc(COR_PLAYER_B), hexc(COR_PLAYER_P))
P_PROX = (hexc(COR_PROX_B), hexc(COR_PROX_P))
P_SHEET = ("#00E0B0", "#00A383")      # notas tocadas pelo player de sheets
P_BASE = ("#FAFAFA", "#141414")


class PianoPanel:
    """O Piano Virtual desenhado dentro da janela principal."""

    def __init__(self, app, parent):
        self.app = app
        self.root = app.root
        self.cfg = carregar_config()
        self.audio = None
        self.ready = False            # sons carregados e prontos
        self.loading = True
        self.load_txt = "Preparando o som do piano..."
        self.load_frac = 0.0
        self.error = None
        self.busy = None              # texto de tarefa longa (ex.: gerando WAV)

        self.keys = self.build_keys()
        self.mapa = {(k["base"], k["shift"]): k for k in self.keys}
        self.whites = [k for k in self.keys if not k["preta"]]
        self.blacks = [k for k in self.keys if k["preta"]]

        self.pressed = {}             # tecla do teclado (keycode) -> tecla do piano
        self.global_press = {}        # tecla do Windows (modo global) -> tecla do piano
        self.mouse_key = None
        self.soando = {}              # midi da tecla -> nota real tocando
        self.pendentes = set()
        self.sheet_pend = {}          # notas da sheet seguradas pelo sustain: char -> midi
        self.sustain = False
        self.transpose = 0
        self.show_names = False
        self.sheet_keys = set()       # teclas acesas pelo player de sheets

        self.gravando = False
        self.eventos = []
        self.t0 = 0.0
        self.ultima = None

        self.musica = None
        self.modo = "livre"           # livre | player | aprender
        self.player = None
        self.aprender = None
        self.vel_idx = 2

        self.global_on = False
        self.gq = queue.Queue()       # teclas do modo global (vêm do gancho de teclado)
        self.msg, self.msg_until = "", 0.0
        self.cfg_mudou = False
        self.audio_atual = None
        self.saidas = []
        self.colors = {}
        self.last_sig = None
        self.last_ui = {}
        self.last_t = time.perf_counter()

        self.frame = tk.Frame(parent, bg=C_BG)
        self.build_ui()
        self.root.bind_all("<KeyPress>", lambda e: self.on_key(e, True), add="+")
        self.root.bind_all("<KeyRelease>", lambda e: self.on_key(e, False), add="+")
        threading.Thread(target=self._deps_thread, daemon=True).start()
        self.tick()

    # ------------------------------------------------------------ montagem
    @staticmethod
    def build_keys():
        keys, midi = [], TECLA_MIN
        for i, c in enumerate(TECLAS_BRANCAS):
            keys.append(dict(midi=midi, preta=False, base=c, shift=False, rotulo=c, idx=i))
            sem = midi % 12
            if sem in (0, 2, 5, 7, 9) and i < len(TECLAS_BRANCAS) - 1:
                keys.append(dict(midi=midi + 1, preta=True, base=c, shift=True,
                                 rotulo=SHIFT_US.get(c, c.upper()), idx=i))
            midi += 1 if sem in (4, 11) else 2
        for k in keys:
            if k["preta"]:
                x = (k["idx"] + 1) * PK_W - PB_W // 2
                k["box"] = (x, 0, x + PB_W, PB_H)
            else:
                x = k["idx"] * PK_W
                k["box"] = (x, 0, x + PK_W, PK_H)
        return keys

    def build_ui(self):
        a, f = self.app, self.frame

        top = tk.Frame(f, bg=C_BG)
        top.pack(fill="x", pady=(12, 0))
        a.label(top, "PIANO VIRTUAL", 15, C_TEXT).pack(side="left")
        self.lbl_glob = a.label(top, "", 8, padx=8, pady=3)
        self.lbl_glob.pack(side="right")
        self.lbl_rec = a.label(top, "", 9, fg="#FF6B6B")
        self.lbl_rec.pack(side="right", padx=(0, 10))

        def row():
            r = tk.Frame(f, bg=C_BG)
            r.pack(fill="x", pady=(8, 0))
            return r

        def btn(parent, text, cmd, side="left"):
            b = a.button(parent, text, cmd, False, 9)
            b.pack(side=side, padx=(0, 5), ipady=4, ipadx=6)
            return b

        r1 = row()
        self.b_rec = btn(r1, "● Gravar", self.alternar_gravacao)
        btn(r1, "Ouvir", self.ouvir_gravacao)
        btn(r1, "Salvar MIDI", self.salvar_midi)
        btn(r1, "Salvar WAV", self.salvar_wav)
        tk.Frame(r1, bg=C_BG, width=10).pack(side="left")
        btn(r1, "Abrir MIDI", self.abrir_midi)
        self.b_play = btn(r1, "▶ Play", self.play_pause)
        btn(r1, "■ Parar", self.parar_musica)
        self.b_vel = btn(r1, "Vel 1.0x", self.mudar_velocidade)
        self.b_learn = btn(r1, "Aprender", self.iniciar_aprender)

        r2 = row()
        btn(r2, "<", lambda: self.mudar_instrumento(-1))
        self.lbl_instr = a.label(r2, self.cfg["instrumento"], 10, C_TEXT, width=17)
        self.lbl_instr.pack(side="left", padx=(0, 5))
        btn(r2, ">", lambda: self.mudar_instrumento(+1))
        tk.Frame(r2, bg=C_BG, width=10).pack(side="left")
        self.b_sus = btn(r2, "Sustain OFF", self.alternar_sustain)
        btn(r2, "−", lambda: self.mudar_transpose(-1))
        self.lbl_tr = a.label(r2, "Transpose +0", 9, C_MUTED, width=12)
        self.lbl_tr.pack(side="left", padx=(0, 5))
        btn(r2, "+", lambda: self.mudar_transpose(+1))
        tk.Frame(r2, bg=C_BG, width=10).pack(side="left")
        self.b_names = btn(r2, "Rótulos: teclas", self.alternar_rotulos)
        self.b_glob = btn(r2, "Modo global OFF", self.alternar_global)

        self.roll = tk.Canvas(f, width=KB_W, height=PROLL_H, bg=C_PANEL, highlightthickness=0)
        self.roll.pack(pady=(10, 0))

        self.kb = tk.Canvas(f, width=KB_W, height=PK_H + 1, bg=C_BG, highlightthickness=0,
                            takefocus=1, cursor="hand2")
        self.kb.pack(pady=(4, 0))
        self.key_items = {}
        for k in self.whites + self.blacks:
            x0, y0, x1, y1 = k["box"]
            p = k["preta"]
            rid = self.kb.create_rectangle(x0, y0, x1 - (0 if p else 1), y1, fill=P_BASE[p],
                                           outline="#141414" if p else "#5A5A5A")
            tid = self.kb.create_text((x0 + x1) / 2, y1 - (6 if p else 8), anchor="s",
                                      text=k["rotulo"], fill="#DDDDDD" if p else "#3C3C3C",
                                      font=("Segoe UI", 7 if p else 8, "bold"))
            self.key_items[k["midi"]] = (rid, tid)
            self.colors[rid] = P_BASE[p]
        self.kb.bind("<ButtonPress-1>", self.on_mouse_down)
        self.kb.bind("<B1-Motion>", self.on_mouse_move)
        self.kb.bind("<ButtonRelease-1>", self.on_mouse_up)

        # configurações de áudio sempre visíveis
        cfgf = tk.Frame(f, bg=C_PANEL)
        cfgf.pack(fill="x", pady=(10, 0))
        self.cfg_rows = [
            ("Volume", lambda: f"{self.cfg['volume']}%", lambda d: self.ajustar("volume", 10 * d, 0, 100, False)),
            ("Reverb", lambda: f"{self.cfg['reverb']}%", lambda d: self.ajustar("reverb", 10 * d, 0, 100, True)),
            ("Chorus", lambda: f"{self.cfg['chorus']}%", lambda d: self.ajustar("chorus", 10 * d, 0, 100, True)),
            ("Sustain", lambda: f"{self.cfg['sustain']}%", lambda d: self.ajustar("sustain", 25 * d, 50, 200, True)),
            ("Latência", lambda: f"{self.cfg['buffer']} ({self.cfg['buffer'] / SR * 1000:.0f} ms)",
             self.ajustar_buffer),
            ("Saída", self.texto_saida, self.ajustar_saida),
        ]
        self.cfg_vals = []
        for i, (name, _val, adj) in enumerate(self.cfg_rows):
            r, c = divmod(i, 3)
            cell = tk.Frame(cfgf, bg=C_PANEL)
            cell.grid(row=r, column=c, sticky="w", padx=(10, 6), pady=4)
            a.label(cell, name, 8, bg=C_PANEL, width=8, anchor="w").pack(side="left")
            b = a.button(cell, "−", lambda d=adj: d(-1), False, 8)
            b.pack(side="left", ipadx=4)
            v = a.label(cell, "", 8, C_ACCENT, C_PANEL, width=14 if i < 5 else 18)
            v.pack(side="left")
            b = a.button(cell, "+", lambda d=adj: d(+1), False, 8)
            b.pack(side="left", ipadx=4)
            self.cfg_vals.append(v)
        self.b_apply = a.button(cfgf, "Aplicar", self.aplicar_cfg, True, 8)
        self.b_apply.grid(row=0, column=3, rowspan=2, sticky="ns", padx=(4, 10), pady=6)
        self.b_apply.grid_remove()

        a.label(f, "Clique no piano e toque pelo teclado ou mouse  ·  Espaço: sustain  ·  "
                   "← →: transpose  ·  ↑ ↓: volume  ·  Alt+P: modo global (tocar com o jogo em foco)",
                8, weight="normal").pack(anchor="w", pady=(8, 0))

    # ------------------------------------------------------------ inicialização do som
    def _deps_thread(self):
        try:
            faltando = []
            for mod, pacote in (("numpy", "numpy"), ("pygame", "pygame-ce")):
                try:
                    __import__(mod)
                except ImportError:
                    faltando.append(pacote)
            if faltando:
                self.load_txt = f"Instalando {', '.join(faltando)} (só na primeira vez, aguarde)..."
                python = sys.executable
                if python.lower().endswith("pythonw.exe"):
                    python = python[:-len("pythonw.exe")] + "python.exe"
                r = subprocess.run([python, "-m", "pip", "install", "--only-binary=:all:", *faltando],
                                   capture_output=True, text=True,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if r.returncode != 0:
                    raise RuntimeError("não consegui instalar " + ", ".join(faltando) + ". "
                                       + (r.stderr or r.stdout)[-300:])
            self.app.ui_q.put(("piano_deps",))
        except Exception as e:
            self.app.ui_q.put(("piano_error", str(e)))

    def init_audio(self):
        global np, pygame
        try:
            import numpy as np
            import pygame
            pygame.init()
            self.audio = Audio(self.cfg)
            self.iniciar_audio()
            self.saidas = listar_saidas()
            self.carregar_banco()
        except Exception as e:
            self.fail(f"Erro ao iniciar o som: {e}")
            _log_error(*sys.exc_info())

    def fail(self, msg):
        self.loading, self.ready, self.error = False, False, msg

    def iniciar_audio(self):
        if not self.audio.iniciar():
            self.avisar(f"Não consegui abrir a saída \"{self.cfg['saida']}\". Usando a padrão do Windows.", 8)
        self.audio_atual = (self.cfg["buffer"], self.cfg.get("saida"))

    def progresso(self, texto, i, n):
        self.load_txt, self.load_frac = texto, i / max(1, n)

    def carregar_banco(self):
        if self.audio is None or (self.loading and self.ready is None):
            return
        self.soltar_todas()
        self.audio.parar_tudo()
        self.soando.clear()
        if self.player:
            self.player.ativos = []
        self.ready, self.loading, self.load_frac = None, True, 0.0   # None = carregando banco
        threading.Thread(target=self._bank_thread, daemon=True).start()

    def _bank_thread(self):
        aviso = None
        try:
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
                    aviso = (f"Não consegui baixar o piano real ({e}). Usando o sintetizado. "
                             "Verifique a internet e escolha Piano Yamaha C5 de novo.")
            self.audio.gerar(lambda i, n: self.progresso(f"Carregando {nome}...", i, n))
            self.app.ui_q.put(("piano_bank", aviso))
        except Exception as e:
            _log_error(*sys.exc_info())
            self.app.ui_q.put(("piano_error", f"Erro ao gerar os sons: {e}"))

    def on_bank_ready(self, aviso):
        self.loading, self.ready = False, True
        self.lbl_instr.config(text=self.cfg["instrumento"])
        if aviso:
            self.avisar(aviso, 10)

    # ------------------------------------------------------------ utilidades
    def avisar(self, texto, seg=4.0):
        self.msg, self.msg_until = texto, time.time() + seg

    def agora(self):
        return time.perf_counter() - self.t0

    def ativas(self):
        s = {k["midi"] for k in self.pressed.values()}
        s |= {k["midi"] for k in self.global_press.values()}
        if self.mouse_key:
            s.add(self.mouse_key["midi"])
        return s

    def key_of_char(self, ch):
        """Nota da sheet ('a', 'Q', '!') -> tecla do piano."""
        vk, shift = note_key(ch)
        return self.mapa.get((chr(vk).lower(), shift))

    def key_at(self, x, y):
        for k in self.blacks + self.whites:
            x0, y0, x1, y1 = k["box"]
            if x0 <= x < x1 and y0 <= y < y1:
                return k
        return None

    # ------------------------------------------------------------ notas da sheet (player)
    def sheet_sound(self, ch, on):
        """Chamado pela thread do player: toca a nota da sheet no piano (se 'som' ligado)."""
        if not (self.ready and self.app.sheet_sound):
            return
        k = self.key_of_char(ch)
        if not k:
            return
        if on:
            midi = k["midi"] + self.transpose
            self.sheet_pend.pop(ch, None)
            self.audio.note_on(("x", ch), midi, 100)
            if self.gravando:
                self.eventos.append((self.agora(), "on", midi, 100, self.cfg["instrumento"]))
        elif self.sustain:
            # pedal ligado: a nota continua soando até desligar o sustain
            self.sheet_pend[ch] = k["midi"] + self.transpose
        else:
            self.audio.note_off(("x", ch))
            if self.gravando:
                self.eventos.append((self.agora(), "off", k["midi"] + self.transpose, 0, None))

    def soltar_sheet_pendentes(self):
        """Solta as notas da sheet que estavam presas pelo sustain."""
        for ch, midi in list(self.sheet_pend.items()):
            self.sheet_pend.pop(ch, None)
            if self.audio:
                self.audio.note_off(("x", ch))
            if self.gravando:
                self.eventos.append((self.agora(), "off", midi, 0, None))

    def sheet_light(self, ch, on):
        k = self.key_of_char(ch)
        if k:
            (self.sheet_keys.add if on else self.sheet_keys.discard)(k["midi"])

    # ------------------------------------------------------------ teclado / mouse
    def on_key(self, e, down):
        w = self.root.focus_get()
        if isinstance(w, (tk.Entry, tk.Text, tk.Listbox)):
            return None
        # Teclas manuais (0 - =) com a janela em foco: tocam a sheet carregada no piano daqui
        hook = getattr(self.app, "hook", None)
        if hook is not None and self.app.sheet_sound and e.keycode in hook.trig:
            self.app.engine.q.put(("down" if down else "up", e.keycode))
            return "break"
        ks = e.keysym
        if down:
            if ks == "space":
                self.alternar_sustain()
                return "break"
            if ks in ("Left", "Right"):
                self.mudar_transpose(1 if ks == "Right" else -1)
                return "break"
            if ks in ("Up", "Down"):
                self.ajustar("volume", 10 if ks == "Up" else -10, 0, 100, False)
                return "break"
        vk = e.keycode
        if not down:
            k = self.pressed.pop(vk, None)
            if k:
                self.soltar(k)
            return None
        if e.state & 0x20004:          # Alt ou Ctrl
            return None
        c = vk_para_tecla(vk)
        if not c or vk in self.pressed:   # repetição automática
            return None
        k = self.mapa.get((c, bool(e.state & 0x1)))
        if k:
            self.pressed[vk] = k
            self.tocar(k)
        return None

    def on_mouse_down(self, e):
        self.kb.focus_set()
        self.mouse_key = self.key_at(e.x, e.y)
        if self.mouse_key:
            self.tocar(self.mouse_key)

    def on_mouse_move(self, e):
        if not self.mouse_key:
            return
        nova = self.key_at(e.x, e.y)
        if nova is not self.mouse_key:
            self.soltar(self.mouse_key)
            self.mouse_key = nova
            if nova:
                self.tocar(nova)

    def on_mouse_up(self, _e):
        if self.mouse_key:
            self.soltar(self.mouse_key)
        self.mouse_key = None

    # ------------------------------------------------------------ modo global
    def alternar_global(self):
        self.soltar_todas()
        self.global_on = not self.global_on
        bipe(self.global_on)
        self.avisar("Modo global LIGADO: o piano toca mesmo com o jogo em foco." if self.global_on
                    else "Modo global desligado.", 5)

    def processar_global(self):
        while True:
            try:
                ev = self.gq.get_nowait()
            except queue.Empty:
                return
            if not self.global_on:
                continue
            if ev[0] == "down":
                _, vk, shift = ev
                if vk in self.global_press:
                    continue
                c = vk_para_tecla(vk)
                k = self.mapa.get((c, shift)) if c else None
                if k:
                    self.global_press[vk] = k
                    self.tocar(k)
            else:
                k = self.global_press.pop(ev[1], None)
                if k:
                    self.soltar(k)

    # ------------------------------------------------------------ tocar
    def tocar(self, k):
        if k["midi"] in self.soando:
            self.parar_som(k)
        midi = k["midi"] + self.transpose
        if self.ready:
            self.audio.note_on(("u", k["midi"]), midi, 100)
        self.soando[k["midi"]] = midi
        self.pendentes.discard(k["midi"])
        if self.gravando:
            self.eventos.append((self.agora(), "on", midi, 100, self.cfg["instrumento"]))
        if self.modo == "aprender":
            self.aprender.tecla(k["midi"], self.transpose)

    def parar_som(self, k):
        midi = self.soando.pop(k["midi"], None)
        if midi is None:
            return
        if self.audio:
            self.audio.note_off(("u", k["midi"]))
        if self.gravando:
            self.eventos.append((self.agora(), "off", midi, 0, None))

    def soltar(self, k):
        if self.sustain:
            self.pendentes.add(k["midi"])
        else:
            self.parar_som(k)

    def soltar_todas(self):
        for k in list(self.pressed.values()) + list(self.global_press.values()):
            self.soltar(k)
        self.pressed.clear()
        self.global_press.clear()
        if self.mouse_key:
            self.soltar(self.mouse_key)
            self.mouse_key = None

    def alternar_sustain(self):
        self.sustain = not self.sustain
        if not self.sustain:
            segurando = self.ativas()
            for k in self.keys:
                if k["midi"] in self.pendentes and k["midi"] not in segurando:
                    self.parar_som(k)
            self.pendentes.clear()
            self.soltar_sheet_pendentes()

    def mudar_transpose(self, d):
        self.transpose = max(-TRANSPOSE_MAX, min(TRANSPOSE_MAX, self.transpose + d))

    def alternar_rotulos(self):
        self.show_names = not self.show_names
        for k in self.keys:
            txt = nome_nota(k["midi"]) if self.show_names else k["rotulo"]
            self.kb.itemconfigure(self.key_items[k["midi"]][1], text=txt)

    # ------------------------------------------------------------ gravador
    def alternar_gravacao(self):
        if not self.gravando:
            self.gravando = True
            self.eventos = []
            self.t0 = time.perf_counter()
            self.avisar("Gravando... toque à vontade. Clique em Parar gravação para terminar.")
            return
        for midi in self.soando.values():
            self.eventos.append((self.agora(), "off", midi, 0, None))
        self.gravando = False
        eventos = sorted(self.eventos, key=lambda e: e[0])
        if not any(e[1] == "on" for e in eventos):
            self.avisar("Nada foi gravado.")
            return
        nome = time.strftime("Gravação %Y-%m-%d %H-%M-%S")
        self.ultima = musica_de_eventos(eventos, nome)
        try:
            os.makedirs(PASTA_GRAVACOES, exist_ok=True)
            exportar_midi(self.ultima, os.path.join(PASTA_GRAVACOES, nome + ".mid"))
            self.avisar(f"Salva em Documentos\\Piano Virtual\\Gravações\\{nome}.mid", 6)
        except Exception as e:
            self.avisar(f"Gravação feita, mas não consegui salvar: {e}", 6)

    def ouvir_gravacao(self):
        if self.gravando:
            self.alternar_gravacao()
        if not self.ultima:
            self.avisar("Nenhuma gravação ainda. Clique em Gravar.")
            return
        self.tocar_musica(self.ultima)

    def dialogo(self, salvar, titulo, tipos, nome=""):
        os.makedirs(PASTA_GRAVACOES, exist_ok=True)
        if salvar:
            return filedialog.asksaveasfilename(parent=self.root, title=titulo, filetypes=tipos,
                                                initialdir=PASTA_GRAVACOES, initialfile=nome,
                                                defaultextension=tipos[0][1][1:]) or None
        return filedialog.askopenfilename(parent=self.root, title=titulo, filetypes=tipos,
                                          initialdir=PASTA_GRAVACOES) or None

    def salvar_midi(self):
        if not self.ultima:
            self.avisar("Nenhuma gravação para salvar. Clique em Gravar.")
            return
        self.soltar_todas()
        caminho = self.dialogo(True, "Salvar MIDI", [("Arquivo MIDI", "*.mid")], self.ultima.nome + ".mid")
        if caminho:
            exportar_midi(self.ultima, caminho)
            self.avisar(f"MIDI salvo: {caminho}")

    def salvar_wav(self):
        if not self.ultima:
            self.avisar("Nenhuma gravação para salvar. Clique em Gravar.")
            return
        if self.busy or np is None:
            return
        self.soltar_todas()
        caminho = self.dialogo(True, "Salvar WAV", [("Áudio WAV", "*.wav")], self.ultima.nome + ".wav")
        if not caminho:
            return
        musica, cfg = self.ultima, dict(self.cfg)

        def trabalho():
            try:
                exportar_wav(musica, caminho, cfg,
                             lambda i, n: setattr(self, "busy", f"Gerando WAV... {100 * i // max(1, n)}%"))
                self.avisar(f"WAV salvo: {caminho}")
            except Exception as e:
                self.avisar(f"Não consegui salvar o WAV: {e}", 6)
            self.busy = None

        self.busy = "Gerando WAV..."
        threading.Thread(target=trabalho, daemon=True).start()

    # ------------------------------------------------------------ MIDI player / aprender
    def encerrar_modo(self):
        if self.player:
            self.player.silenciar()
        self.player = None
        self.aprender = None
        self.modo = "livre"

    def tocar_musica(self, musica):
        if not self.ready:
            self.avisar("Espere o som do piano terminar de carregar.")
            return
        self.encerrar_modo()
        self.musica = musica
        self.player = Player(musica, self.audio)
        self.modo = "player"

    def abrir_midi(self):
        self.soltar_todas()
        caminho = self.dialogo(False, "Abrir MIDI", [("Arquivo MIDI", "*.mid *.midi"), ("Todos", "*.*")])
        if not caminho:
            return None
        try:
            musica = importar_midi(caminho)
        except Exception as e:
            self.avisar(f"Não consegui abrir o MIDI: {e}", 6)
            return None
        self.tocar_musica(musica)
        self.avisar(f"Tocando: {musica.nome}  (clique em Aprender para treinar esta música)")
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
        self.avisar("Toque as teclas VERDES. A música espera você.", 6)

    # ------------------------------------------------------------ instrumento / config
    def mudar_instrumento(self, d):
        if self.audio is None or self.loading:
            return
        i = (INSTRUMENTOS.index(self.cfg["instrumento"]) + d) % len(INSTRUMENTOS)
        self.cfg["instrumento"] = INSTRUMENTOS[i]
        self.lbl_instr.config(text=self.cfg["instrumento"])
        salvar_config(self.cfg)
        self.carregar_banco()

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
        if not self.saidas and pygame is not None:
            self.saidas = listar_saidas()
        opcoes = [None] + self.saidas
        atual = self.cfg.get("saida")
        i = opcoes.index(atual) if atual in opcoes else 0
        i = (i + d) % len(opcoes)
        if opcoes[i] != atual:
            self.cfg["saida"] = opcoes[i]
            self.cfg_mudou = True
            salvar_config(self.cfg)

    def texto_saida(self):
        nome = self.cfg.get("saida") or "Padrão do Windows"
        return nome if len(nome) <= 22 else nome[:21] + "…"

    def aplicar_cfg(self):
        if not self.cfg_mudou or self.audio is None or self.loading:
            return
        self.cfg_mudou = False
        self.soltar_todas()
        if self.player:
            self.player.silenciar()
        if self.audio_atual != (self.cfg["buffer"], self.cfg.get("saida")):
            self.iniciar_audio()
        self.carregar_banco()

    def shutdown(self):
        try:
            if self.gravando:
                self.alternar_gravacao()      # salva o que estava gravando
            if self.audio:
                self.audio.parar_tudo()
            if pygame is not None:
                pygame.quit()
        except Exception:
            pass

    # ------------------------------------------------------------ loop de desenho
    def tick(self):
        now = time.perf_counter()
        dt, self.last_t = min(0.1, now - self.last_t), now
        try:
            self.processar_global()
            if self.ready:
                vel = VELOCIDADES[self.vel_idx]
                if self.modo == "player":
                    self.player.update(dt, vel)
                elif self.modo == "aprender":
                    self.aprender.update(dt, vel)
            self.draw_roll()
            self.draw_keys()
            self.update_ui()
        except Exception:
            _log_error(*sys.exc_info())
        self.root.after(15, self.tick)

    def set_text(self, widget, key, text, **kw):
        val = (text, tuple(sorted(kw.items())))
        if self.last_ui.get(key) != val:
            self.last_ui[key] = val
            widget.config(text=text, **kw)

    def update_ui(self):
        ativo = lambda on, cor: dict(bg=cor if on else C_PANEL2, fg=C_DARKTX if on else C_TEXT,
                                     activebackground=cor if on else C_PANEL2)
        self.set_text(self.b_rec, "rec", "■ Parar gravação" if self.gravando else "● Gravar",
                      **ativo(self.gravando, "#E05050"))
        tocando = self.modo == "player" and self.player.tocando
        self.set_text(self.b_play, "play", "❚❚ Pause" if tocando else "▶ Play", **ativo(tocando, "#6CB6FF"))
        self.set_text(self.b_vel, "vel", f"Vel {VELOCIDADES[self.vel_idx]}x")
        self.set_text(self.b_learn, "learn", "Aprender", **ativo(self.modo == "aprender", "#6EE182"))
        self.set_text(self.b_sus, "sus", f"Sustain {'ON' if self.sustain else 'OFF'}",
                      **ativo(self.sustain, "#6EE182"))
        self.set_text(self.lbl_tr, "tr", f"Transpose {self.transpose:+d}",
                      fg="#FFC850" if self.transpose else C_MUTED)
        self.set_text(self.b_names, "names", "Rótulos: notas" if self.show_names else "Rótulos: teclas")
        self.set_text(self.b_glob, "glob", f"Modo global {'ON' if self.global_on else 'OFF'}",
                      **ativo(self.global_on, "#E68C28"))
        self.set_text(self.lbl_glob, "gbadge", "GLOBAL ON" if self.global_on else "",
                      bg="#E68C28" if self.global_on else C_BG, fg=C_DARKTX)
        rec = f"● GRAVANDO {tempo_fmt(self.agora())}" if self.gravando else ""
        self.set_text(self.lbl_rec, "recl", rec)
        for i, (_n, val, _a) in enumerate(self.cfg_rows):
            self.set_text(self.cfg_vals[i], f"cfg{i}", val())
        if self.last_ui.get("apply") != self.cfg_mudou:
            self.last_ui["apply"] = self.cfg_mudou
            (self.b_apply.grid if self.cfg_mudou else self.b_apply.grid_remove)()

    def draw_roll(self):
        msg = self.msg if self.msg and time.time() < self.msg_until else ""
        moving = self.modo != "livre" and self.ready
        sig = (self.modo, self.loading, self.load_txt, round(self.load_frac, 2), self.error, msg,
               self.busy, self.cfg["instrumento"])
        if not moving and sig == self.last_sig:
            return
        self.last_sig = sig
        c, W, H = self.roll, KB_W, PROLL_H
        c.delete("all")
        for k in self.whites:
            if k["midi"] % 12 == 0:
                c.create_line(k["box"][0], 4, k["box"][0], H - 4, fill="#2B2E37")

        if self.error:
            c.create_text(W / 2, H / 2, text=f"Piano sem som: {self.error}\n"
                                             "(o player de sheets continua funcionando)",
                          fill="#FF6B6B", font=("Segoe UI", 9, "bold"), width=W - 40, justify="center")
        elif self.loading:
            c.create_text(W / 2, H / 2 - 14, text=self.load_txt, fill=C_TEXT, font=("Segoe UI", 10, "bold"))
            c.create_rectangle(W / 2 - 200, H / 2 + 4, W / 2 + 200, H / 2 + 12, fill=C_PANEL2, width=0)
            c.create_rectangle(W / 2 - 200, H / 2 + 4, W / 2 - 200 + 400 * self.load_frac, H / 2 + 12,
                               fill=P_USER[0], width=0)
        elif moving:
            self.draw_notes(c, W, H)
        else:
            c.create_text(W / 2, H / 2 - 6, text="Clique no piano e toque pelo teclado ou mouse   ·   "
                                                 "Abrir MIDI para ouvir ou aprender uma música",
                          fill="#5A5F6E", font=("Segoe UI", 10, "bold"))
            if self.cfg["instrumento"] == PIANO_REAL:
                c.create_text(W / 2, H - 10, text="Som: Salamander Grand Piano (Yamaha C5) por Alexander Holm, "
                                                  "licença CC-BY 3.0", fill="#50556A", font=("Segoe UI", 7))
        aviso = self.busy or msg
        if aviso:
            t = c.create_text(W / 2, 22, text=aviso, fill="#FFE696", font=("Segoe UI", 9, "bold"),
                              width=W - 60)
            x0, y0, x1, y1 = c.bbox(t)
            r = c.create_rectangle(x0 - 10, y0 - 4, x1 + 10, y1 + 4, fill="#323228", width=0)
            c.tag_lower(r, t)

    def draw_notes(self, c, W, H):
        if self.modo == "player":
            m, pos = self.player.m, self.player.pos
            mapear = dobrar
        else:
            m, pos = self.aprender.m, self.aprender.pos
            mapear = lambda mi: dobrar(mi - self.transpose)
        por_midi = {k["midi"]: k for k in self.keys}
        lo = bisect.bisect_left(m.inicios, pos - m.maxdur - 0.1)
        hi = bisect.bisect_right(m.inicios, pos + PJANELA)
        atual = self.aprender.i if self.modo == "aprender" else -1
        for i in range(lo, hi):
            ini, fim, mi, _, _ = m.notas[i]
            if fim < pos:
                continue
            k = por_midi.get(mapear(mi))
            if not k:
                continue
            p = k["preta"]
            yb = H - (ini - pos) / PJANELA * H
            yt = H - (fim - pos) / PJANELA * H
            if self.modo == "aprender":
                ac = self.aprender.acorde_de[i]
                cor = "#464B55" if ac < atual else (P_ALVO[p] if ac == atual
                                                     else ("#C8AA3C" if p else "#F0D264"))
            else:
                cor = P_PLAY[p]
            x0, _, x1, _ = k["box"]
            c.create_rectangle(x0 + 2, yt, x1 - 2, max(yb, yt + 5), fill=cor, width=0)
        if self.modo == "player":
            p = self.player
            estado = "Fim" if p.fim else ("Tocando" if p.tocando else "Pausado")
            info = f"{estado}: {m.nome}   {tempo_fmt(p.pos)} / {tempo_fmt(m.duracao)}   {VELOCIDADES[self.vel_idx]}x"
            frac, cor = min(1, max(0, p.pos) / max(0.01, m.duracao)), P_PLAY[0]
        else:
            a = self.aprender
            info = (f"Aprendendo: {m.nome}   Pontos: {a.pontos}   Acertos: {a.acertos}   Erros: {a.erros}   "
                    f"Precisão: {a.precisao():.0f}%   Combo: {a.combo}   {VELOCIDADES[self.vel_idx]}x")
            frac, cor = a.i / len(a.acordes), P_ALVO[0]
            if a.fim:
                c.create_rectangle(W / 2 - 220, H / 2 - 30, W / 2 + 220, H / 2 + 30, fill="#282C37",
                                   outline=P_ALVO[0], width=2)
                c.create_text(W / 2, H / 2 - 9, text=f"Fim!  Precisão {a.precisao():.0f}%", fill=C_TEXT,
                              font=("Segoe UI", 14, "bold"))
                c.create_text(W / 2, H / 2 + 15, text=f"Pontos: {a.pontos}  ·  clique em Aprender para sair",
                              fill=C_MUTED, font=("Segoe UI", 9, "bold"))
        c.create_text(8, 6, anchor="nw", text=info, fill=C_TEXT, font=("Segoe UI", 8, "bold"))
        c.create_rectangle(8, H - 8, W - 8, H - 4, fill="#32363F", width=0)
        c.create_rectangle(8, H - 8, 8 + (W - 16) * frac, H - 4, fill=cor, width=0)

    def draw_keys(self):
        usuario = self.ativas()
        tocando = self.player.teclas_ativas() if self.modo == "player" and self.player else set()
        alvo = prox = set()
        if self.modo == "aprender" and self.aprender and not self.aprender.fim:
            alvo = self.aprender.alvo(self.transpose) - self.aprender.feitos
            prox = self.aprender.alvo(self.transpose, self.aprender.i + 1)
        sheet = self.sheet_keys
        for k in self.keys:
            m, p = k["midi"], k["preta"]
            if m in usuario:
                cor = P_USER[p]
            elif m in alvo:
                cor = P_ALVO[p]
            elif m in sheet:
                cor = P_SHEET[p]
            elif m in tocando:
                cor = P_PLAY[p]
            elif m in prox:
                cor = P_PROX[p]
            else:
                cor = P_BASE[p]
            rid = self.key_items[m][0]
            if self.colors.get(rid) != cor:
                self.colors[rid] = cor
                self.kb.itemconfigure(rid, fill=cor)


# ---------------------------------------------------------------- JANELA
class App:
    def __init__(self):
        self.cfg = {"bpm": BPM_DEFAULT, "arp": ARP_DEFAULT}
        self.paused = False
        self.ui_q = queue.Queue()
        self.loaded_text = ""
        self.loaded_steps = []
        self.loaded_title = ""
        self.dirty = False
        self.last = None
        self.hwnd = None
        self.library = []        # [{"id", "title", "sheet", "steps"}]
        self.lib_view = []       # ids na ordem mostrada na lista
        self.lib_sel = None      # id da música aberta no formulário
        self.flash_job = None
        self.sheet_sound = False     # tocar as notas da sheet no som do piano
        self.pinned = True

        self.root = tk.Tk()
        self.root.report_callback_exception = _log_error
        self.root.title("Dark Piano")
        self.root.configure(bg=C_BG)
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)
        self.build()

        self.engine = Engine(self)
        self.engine.start()
        self.restore()
        self.load_library()
        self.show_tab("player")

        self.root.update_idletasks()
        self.hwnd = user32.GetAncestor(self.root.winfo_id(), GA_ROOT)
        try:  # barra de título escura
            ctypes.WinDLL("dwmapi").DwmSetWindowAttribute(
                wt.HWND(self.hwnd), 20, ctypes.byref(ctypes.c_int(1)), 4)
        except Exception:
            pass

        # Clicar fora dos campos de texto tira o foco deles; senão 0 - = digitam no campo
        # em vez de tocar a sheet (o piano ignora o teclado enquanto você digita)
        self.root.bind_all("<Button-1>", self.on_click_focus, add="+")
        self.hook = Hook(self)
        self.hook.start()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.poll()

    # ---- helpers
    def in_gui(self):
        return bool(self.hwnd) and user32.GetForegroundWindow() == self.hwnd

    @staticmethod
    def font(size, weight="bold", family="Segoe UI"):
        return (family, size, weight)

    def label(self, parent, text, size=9, fg=C_MUTED, bg=C_BG, weight="bold", family="Segoe UI", **kw):
        return tk.Label(parent, text=text, font=self.font(size, weight, family), fg=fg, bg=bg, **kw)

    def button(self, parent, text, command, primary=True, size=9):
        bg, fg = (C_ACCENT, C_DARKTX) if primary else (C_PANEL2, C_TEXT)
        def run():
            # tira o foco do editor/campos: senão 0 - = digitam no texto em vez de tocar
            if isinstance(self.root.focus_get(), (tk.Entry, tk.Text)):
                self.root.focus_set()
            command()
        return tk.Button(parent, text=text, command=run, font=self.font(size), bg=bg, fg=fg,
                         activebackground=bg, activeforeground=fg, relief="flat", bd=0,
                         cursor="hand2", highlightthickness=0)

    def entry(self, parent, var, **kw):
        return tk.Entry(parent, textvariable=var, font=("Segoe UI", 10), bg=C_PANEL2, fg=C_TEXT,
                        insertbackground=C_TEXT, relief="flat", highlightthickness=0, **kw)

    def textbox(self, parent, height):
        return tk.Text(parent, height=height, width=10, font=("Consolas", 10), bg=C_PANEL2, fg=C_TEXT,
                       insertbackground=C_TEXT, relief="flat", wrap="word", padx=6, pady=6,
                       undo=True, selectbackground="#3A3D44", highlightthickness=0)

    def send(self, *cmd):
        self.engine.q.put(cmd)

    def flash(self, msg, ms=3500):
        """Mostra um aviso rápido no lugar do subtítulo."""
        if self.flash_job:
            self.root.after_cancel(self.flash_job)
        self.sub.config(text=msg, fg=C_ACCENT)
        self.flash_job = self.root.after(ms, self.show_subtitle)

    def show_subtitle(self):
        self.flash_job = None
        title = self.loaded_title if (self.loaded_title and not self.dirty) else ""
        self.sub.config(text=f"♪ {title}" if title else "Virtual Piano Controller", fg=C_MUTED)

    # ---- montagem da interface
    def build(self):
        main = tk.Frame(self.root, bg=C_BG)
        main.pack(fill="both", expand=True)
        r = tk.Frame(main, bg=C_BG)                 # coluna da esquerda: player / biblioteca
        r.pack(side="left", fill="y", anchor="n")
        tk.Frame(main, bg=C_PANEL2, width=1).pack(side="left", fill="y", pady=12)
        self.piano = PianoPanel(self, main)         # coluna da direita: piano virtual
        self.piano.frame.pack(side="left", fill="y", anchor="n", padx=16)

        head = tk.Frame(r, bg=C_BG)
        head.pack(fill="x", padx=16, pady=(12, 0))
        left = tk.Frame(head, bg=C_BG)
        left.pack(side="left")
        self.label(left, "MANUAL PIANO", 15, C_TEXT).pack(anchor="w")
        self.sub = self.label(left, "Virtual Piano Controller", 9, weight="normal", anchor="w", width=36)
        self.sub.pack(anchor="w")
        self.status = self.label(head, "EMPTY", 9, width=13, pady=6)
        self.status.pack(side="right", anchor="n", pady=(4, 0))

        # abas + botão do piano virtual
        tabs = tk.Frame(r, bg=C_BG)
        tabs.pack(fill="x", padx=16, pady=(12, 0))
        self.tab_btns = {}
        for key, text in (("player", "PLAYER"), ("lib", "BIBLIOTECA")):
            b = self.label(tabs, text, 9, padx=14, pady=5, cursor="hand2")
            b.pack(side="left", padx=(0, 4))
            b.bind("<Button-1>", lambda _e, k=key: self.show_tab(k))
            self.tab_btns[key] = b
        self.pin_btn = self.label(tabs, "", 8, padx=8, pady=5, cursor="hand2")
        self.pin_btn.pack(side="right")
        self.pin_btn.bind("<Button-1>", lambda _e: self.set_pinned(not self.pinned))

        content = tk.Frame(r, bg=C_BG)
        content.pack(fill="x")
        content.columnconfigure(0, weight=1)
        self.tabs = {"player": tk.Frame(content, bg=C_BG), "lib": tk.Frame(content, bg=C_BG)}
        for f in self.tabs.values():
            f.grid(row=0, column=0, sticky="nsew")
        self.build_player(self.tabs["player"])
        self.build_library(self.tabs["lib"])

        trig = " / ".join(TRIGGERS)
        self.label(r, f"MANUAL ({trig})  ·  AUTO {KEY_AUTO} / {KEY_STOP}  ·  "
                      f"{KEY_UNDO}: UNDO  ·  {KEY_PAUSE}: PAUSE", 8) \
            .pack(pady=(10, 12))

    def build_player(self, r):
        row = tk.Frame(r, bg=C_BG)
        row.pack(fill="x", padx=16, pady=(14, 0))
        self.label(row, "MUSIC PROGRESS").pack(side="left")
        self.prog_txt = self.label(row, "0 / 0  ·  0%", fg=C_ACCENT)
        self.prog_txt.pack(side="right")
        self.bar = tk.Canvas(r, width=440, height=6, bg=C_PANEL2, highlightthickness=0)
        self.bar.pack(padx=16, pady=(6, 0))
        self.bar_rect = self.bar.create_rectangle(0, 0, 0, 6, fill=C_ACCENT, width=0)

        pan = tk.Frame(r, bg=C_BG)
        pan.pack(fill="x", padx=16, pady=(12, 0))
        lp = tk.Frame(pan, bg=C_PANEL, width=212, height=86)
        lp.pack(side="left")
        lp.pack_propagate(False)
        self.label(lp, "NOW PLAYING", 8, C_ACCENT, C_PANEL).pack(anchor="w", padx=10, pady=(6, 0))
        self.now = self.label(lp, "—", 24, C_ACCENT, C_PANEL, family="Consolas")
        self.now.pack(expand=True)
        rp = tk.Frame(pan, bg=C_PANEL, width=220, height=86)
        rp.pack(side="right")
        rp.pack_propagate(False)
        self.label(rp, "ANTERIORES", 8, bg=C_PANEL).pack(anchor="w", padx=10, pady=(6, 0))
        self.prev = self.label(rp, "—", 9, bg=C_PANEL, weight="normal", family="Consolas", anchor="w")
        self.prev.pack(fill="x", padx=10)
        self.label(rp, "PRÓXIMAS NOTAS", 8, C_TEXT, C_PANEL).pack(anchor="w", padx=10, pady=(4, 0))
        self.next = self.label(rp, "—", 10, C_TEXT, C_PANEL, family="Consolas", anchor="w")
        self.next.pack(fill="x", padx=10)

        ar = tk.Frame(r, bg=C_BG)
        ar.pack(fill="x", padx=16, pady=(12, 0))
        vcmd = (r.register(lambda p: p == "" or (p.isdigit() and len(p) <= 3)), "%P")
        self.bpm_var = tk.StringVar(value=str(BPM_DEFAULT))
        self.arp_var = tk.StringVar(value=str(ARP_DEFAULT))
        for text, var in (("BPM", self.bpm_var), ("ARP ms", self.arp_var)):
            self.label(ar, text).pack(side="left")
            tk.Entry(ar, textvariable=var, width=4, font=("Consolas", 11, "bold"), bg=C_PANEL2,
                     fg=C_ACCENT, insertbackground=C_TEXT, relief="flat", justify="center",
                     validate="key", validatecommand=vcmd).pack(side="left", padx=(6, 12), ipady=3)
        self.bpm_var.trace_add("write", self.on_cfg)
        self.arp_var.trace_add("write", self.on_cfg)
        self.button(ar, f"■  STOP ({KEY_STOP})", lambda: self.send("stop"), False) \
            .pack(side="right", ipady=4, ipadx=8)
        self.button(ar, f"▶  AUTO ({KEY_AUTO})", lambda: self.send("auto")) \
            .pack(side="right", padx=(0, 8), ipady=4, ipadx=8)

        er = tk.Frame(r, bg=C_BG)
        er.pack(fill="x", padx=16, pady=(12, 4))
        self.label(er, "SHEET EDITOR").pack(side="left")
        self.steps_lbl = self.label(er, "0 STEPS", fg=C_ACCENT)
        self.steps_lbl.pack(side="right")
        self.sound_btn = self.label(er, "", 8, padx=8, pady=2, cursor="hand2")
        self.sound_btn.pack(side="right", padx=(0, 10))
        self.sound_btn.bind("<Button-1>", lambda _e: self.set_sheet_sound(not self.sheet_sound))
        self.editor = self.textbox(r, 10)
        self.editor.pack(fill="x", padx=16)
        self.editor.tag_configure("cur", background=C_ACCENT, foreground=C_DARKTX)
        self.editor.bind("<<Modified>>", self.on_modified)

        br = tk.Frame(r, bg=C_BG)
        br.pack(fill="x", padx=16, pady=(12, 0))
        br.columnconfigure((0, 1), weight=1, uniform="b")
        self.button(br, "▶  LOAD SHEET", self.on_load, True, 10) \
            .grid(row=0, column=0, sticky="ew", padx=(0, 6), ipady=9)
        self.button(br, f"↺  RESET ({KEY_RESET})", lambda: self.send("reset"), False, 10) \
            .grid(row=0, column=1, sticky="ew", padx=(6, 0), ipady=9)

    def build_library(self, r):
        top = tk.Frame(r, bg=C_BG)
        top.pack(fill="x", padx=16, pady=(14, 0))
        self.label(top, "BUSCAR").pack(side="left")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.refresh_list())
        self.entry(top, self.search_var).pack(side="left", fill="x", expand=True, padx=(8, 8), ipady=4)
        self.button(top, "＋  NOVA", self.lib_new).pack(side="right", ipady=3, ipadx=8)

        lf = tk.Frame(r, bg=C_PANEL2)
        lf.pack(fill="x", padx=16, pady=(10, 0))
        self.listbox = tk.Listbox(lf, height=8, font=("Segoe UI", 10), bg=C_PANEL2, fg=C_TEXT,
                                  selectbackground=C_ACCENT, selectforeground=C_DARKTX,
                                  relief="flat", bd=0, highlightthickness=0, activestyle="none",
                                  exportselection=False)
        sb = tk.Scrollbar(lf, command=self.listbox.yview)
        self.listbox.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.listbox.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=4)
        self.listbox.bind("<<ListboxSelect>>", self.on_lib_select)
        self.listbox.bind("<Double-Button-1>", lambda _e: self.lib_play())
        self.listbox.bind("<Return>", lambda _e: self.lib_play())

        self.lib_info = self.label(r, "", 8, weight="normal")
        self.lib_info.pack(anchor="w", padx=16, pady=(4, 0))

        self.label(r, "TÍTULO").pack(anchor="w", padx=16, pady=(6, 4))
        self.title_var = tk.StringVar()
        self.entry(r, self.title_var).pack(fill="x", padx=16, ipady=4)

        sr = tk.Frame(r, bg=C_BG)
        sr.pack(fill="x", padx=16, pady=(10, 4))
        self.label(sr, "SHEET").pack(side="left")
        self.lib_steps = self.label(sr, "", fg=C_ACCENT)
        self.lib_steps.pack(side="right")
        self.lib_text = self.textbox(r, 5)
        self.lib_text.pack(fill="x", padx=16)
        self.lib_text.bind("<<Modified>>", self.on_lib_text)

        br = tk.Frame(r, bg=C_BG)
        br.pack(fill="x", padx=16, pady=(12, 0))
        br.columnconfigure((0, 1, 2, 3), weight=1, uniform="l")
        for col, (text, cmd, primary) in enumerate((
                ("▶  TOCAR", self.lib_play, True),
                ("💾  SALVAR", self.lib_save, False),
                ("🗑  EXCLUIR", self.lib_delete, False),
                ("📂  IMPORTAR", self.lib_import, False))):
            self.button(br, text, cmd, primary, 9).grid(
                row=0, column=col, sticky="ew", padx=(0 if col == 0 else 3, 0 if col == 3 else 3), ipady=9)

    def on_click_focus(self, e):
        w = e.widget
        if isinstance(w, tk.Widget) and not isinstance(w, (tk.Entry, tk.Text, tk.Listbox, tk.Scrollbar)):
            if isinstance(self.root.focus_get(), (tk.Entry, tk.Text, tk.Listbox)):
                self.root.focus_set()

    def show_tab(self, name):
        self.tabs[name].tkraise()
        if name == "player" and isinstance(self.root.focus_get(), (tk.Entry, tk.Text, tk.Listbox)):
            self.root.focus_set()
        for key, b in self.tab_btns.items():
            on = key == name
            b.config(bg=C_PANEL2 if on else C_BG, fg=C_ACCENT if on else C_MUTED)
        if name == "lib":
            self.listbox.focus_set()

    # ---- eventos do player
    def on_cfg(self, *_):
        b, a = self.bpm_var.get(), self.arp_var.get()
        if b.isdigit():
            self.cfg["bpm"] = min(max(int(b), 20), 999)
        if a.isdigit():
            self.cfg["arp"] = min(max(int(a), 0), 500)

    def on_modified(self, _=None):
        if not self.editor.edit_modified():
            return
        self.editor.edit_modified(False)
        dirty = self.editor.get("1.0", "end-1c") != self.loaded_text
        if dirty != self.dirty:
            self.dirty = dirty
            if dirty:
                self.editor.tag_remove("cur", "1.0", "end")
            self.show_status()
            if not self.flash_job:
                self.show_subtitle()

    def on_load(self):
        text = self.editor.get("1.0", "end-1c")
        self.apply_sheet(text, parse_sheet(text), "")
        self.save()

    def apply_sheet(self, text, steps, title=""):
        self.loaded_text, self.loaded_steps, self.loaded_title = text, steps, title
        self.dirty = False
        self.send("load", steps)
        if not self.flash_job:
            self.show_subtitle()

    def set_editor(self, text):
        self.editor.delete("1.0", "end")
        self.editor.insert("1.0", text)
        self.editor.edit_reset()
        self.editor.edit_modified(False)

    # ---- biblioteca
    def item(self, item_id):
        for it in self.library:
            if it["id"] == item_id:
                return it
        return None

    def load_library(self):
        items = []
        try:
            with open(LIB_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            raw = data.get("items", []) if isinstance(data, dict) else []
        except (OSError, ValueError):
            raw = []
        changed = False
        for it in raw:
            if not (isinstance(it, dict) and isinstance(it.get("sheet"), str)):
                continue
            steps = it.get("steps")
            if not isinstance(steps, list) or not valid_steps(steps):
                steps = parse_sheet(it["sheet"])     # cache inválido: refaz uma vez só
                changed = True
            items.append({"id": str(it.get("id") or os.urandom(6).hex()),
                          "title": str(it.get("title") or "Sem título"),
                          "sheet": it["sheet"], "steps": steps})
        self.library = items
        if changed:
            self.save_library()
        self.refresh_list()
        self.form_fill(None)

    def save_library(self):
        data = {"version": 1, "items": self.library}
        tmp = LIB_FILE + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, LIB_FILE)
        except OSError:
            self.flash("Não consegui salvar a biblioteca no disco.")

    def refresh_list(self):
        q = self.search_var.get().strip().casefold()
        shown = sorted((it for it in self.library if q in it["title"].casefold()),
                       key=lambda it: it["title"].casefold())
        self.lib_view = [it["id"] for it in shown]
        self.listbox.delete(0, "end")
        for it in shown:
            self.listbox.insert("end", f"  {it['title']}    ·  {len(it['steps'])} passos")
        if self.lib_sel in self.lib_view:
            i = self.lib_view.index(self.lib_sel)
            self.listbox.selection_set(i)
            self.listbox.see(i)
        n = len(self.library)
        if not n:
            self.lib_info.config(text="Biblioteca vazia: cole uma sheet abaixo, dê um título e clique em SALVAR.")
        else:
            self.lib_info.config(text=f"{len(shown)} de {n} músicas  ·  duplo clique para tocar")

    def form_fill(self, it):
        self.lib_sel = it["id"] if it else None
        self.title_var.set(it["title"] if it else "")
        self.lib_text.delete("1.0", "end")
        self.lib_text.insert("1.0", it["sheet"] if it else "")
        self.lib_text.edit_reset()
        self.lib_text.edit_modified(False)
        self.update_lib_steps()

    def form_values(self):
        return self.title_var.get().strip(), self.lib_text.get("1.0", "end-1c").strip("\n")

    def form_dirty(self):
        title, sheet = self.form_values()
        it = self.item(self.lib_sel) if self.lib_sel else None
        if it is None:
            return bool(title or sheet.strip())
        return title != it["title"] or sheet != it["sheet"]

    def confirm_discard(self):
        """True se pode trocar de música (salvando ou descartando o que foi editado)."""
        if not self.form_dirty():
            return True
        ans = messagebox.askyesnocancel("Biblioteca", "Salvar as alterações desta música antes?",
                                        parent=self.root)
        if ans is None:
            return False
        if ans:
            return self.lib_save() is not None
        return True

    def update_lib_steps(self):
        sheet = self.lib_text.get("1.0", "end-1c")
        n = len(parse_sheet(sheet)) if sheet.strip() else 0
        self.lib_steps.config(text=f"{n} STEPS" if n else "")

    def on_lib_text(self, _=None):
        if self.lib_text.edit_modified():
            self.lib_text.edit_modified(False)
            self.update_lib_steps()

    def on_lib_select(self, _=None):
        sel = self.listbox.curselection()
        if not sel:
            return
        new_id = self.lib_view[sel[0]]
        if new_id == self.lib_sel:
            return
        if not self.confirm_discard():
            self.refresh_list()          # volta a seleção pra música anterior
            return
        self.form_fill(self.item(new_id))
        self.refresh_list()

    def lib_new(self):
        if not self.confirm_discard():
            return
        self.listbox.selection_clear(0, "end")
        self.form_fill(None)
        self.refresh_list()
        self.lib_text.focus_set()

    def lib_save(self):
        title, sheet = self.form_values()
        if not sheet.strip():
            self.flash("Cole uma sheet antes de salvar.")
            return None
        title = title or "Sem título"
        it = self.item(self.lib_sel) if self.lib_sel else None
        if it and it["title"] == title and it["sheet"] == sheet:
            return it                       # nada mudou
        steps = parse_sheet(sheet)
        if it:
            it.update(title=title, sheet=sheet, steps=steps)
        else:
            it = {"id": os.urandom(6).hex(), "title": title, "sheet": sheet, "steps": steps}
            self.library.append(it)
        self.save_library()
        self.form_fill(it)
        self.refresh_list()
        self.flash(f"Salvo: {title}")
        return it

    def lib_play(self):
        it = self.lib_save()
        if not it:
            return
        self.set_editor(it["sheet"])
        self.apply_sheet(it["sheet"], it["steps"], it["title"])   # usa os passos já salvos
        self.save()
        self.show_tab("player")

    def lib_delete(self):
        it = self.item(self.lib_sel) if self.lib_sel else None
        if not it:
            self.form_fill(None)
            return
        if not messagebox.askyesno("Biblioteca", f"Excluir \"{it['title']}\" da biblioteca?",
                                   parent=self.root):
            return
        self.library.remove(it)
        self.save_library()
        self.form_fill(None)
        self.refresh_list()
        self.flash(f"Excluído: {it['title']}")

    def lib_import(self):
        if not self.confirm_discard():
            return
        paths = filedialog.askopenfilenames(parent=self.root, title="Importar sheets (.txt)",
                                            filetypes=[("Sheets", "*.txt"), ("Todos", "*.*")])
        added = 0
        last = None
        for p in paths:
            try:
                with open(p, "rb") as f:
                    raw = f.read()
            except OSError:
                continue
            for enc in ("utf-8-sig", "cp1252", "latin-1"):
                try:
                    text = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            text = text.replace("\r", "")
            title = os.path.splitext(os.path.basename(p))[0]
            first = text.split("\n", 1)[0].strip()
            if first.startswith("#"):              # 1ª linha "# Título" vira o título
                title = first[1:].strip() or title
                text = text.split("\n", 1)[1] if "\n" in text else ""
            text = text.strip("\n")
            if not text.strip():
                continue
            last = {"id": os.urandom(6).hex(), "title": title, "sheet": text, "steps": parse_sheet(text)}
            self.library.append(last)
            added += 1
        if added:
            self.save_library()
            self.form_fill(last)
            self.refresh_list()
            self.flash(f"{added} música(s) importada(s).")

    # ---- opções
    def set_sheet_sound(self, on):
        self.sheet_sound = on
        self.sound_btn.config(text="🔊 SOM NO PIANO" if on else "🔇 SOM NO PIANO",
                              bg=C_ACCENT if on else C_PANEL2, fg=C_DARKTX if on else C_MUTED)

    def set_pinned(self, on):
        self.pinned = on
        self.root.attributes("-topmost", on)
        self.pin_btn.config(text="📌 SEMPRE NO TOPO" if on else "📌 NORMAL",
                            bg=C_PANEL2 if on else C_BG, fg=C_ACCENT if on else C_MUTED)

    # ---- salvar / restaurar no disco
    def restore(self):
        data = {}
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            pass
        if str(data.get("bpm", "")).isdigit():
            self.bpm_var.set(str(data["bpm"]))
        if str(data.get("arp", "")).isdigit():
            self.arp_var.set(str(data["arp"]))
        text = data.get("sheet", "") if isinstance(data.get("sheet"), str) else ""
        title = data.get("title", "") if isinstance(data.get("title"), str) else ""
        self.set_sheet_sound(bool(data.get("sheet_sound", False)))
        self.set_pinned(bool(data.get("pinned", True)))
        steps = data.get("steps")
        if not isinstance(steps, list) or not valid_steps(steps):
            steps = parse_sheet(text)            # cache inválido: refaz
        self.set_editor(text)
        self.apply_sheet(text, steps, title)

    def save(self):
        data = {"version": 1, "sheet": self.loaded_text, "steps": self.loaded_steps,
                "title": self.loaded_title, "bpm": self.cfg["bpm"], "arp": self.cfg["arp"],
                "sheet_sound": self.sheet_sound, "pinned": self.pinned}
        tmp = DATA_FILE + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, DATA_FILE)
        except OSError:
            pass

    def on_close(self):
        if self.form_dirty():
            ans = messagebox.askyesnocancel("Biblioteca", "Salvar a música que você está editando na biblioteca?",
                                            parent=self.root)
            if ans is None:
                return
            if ans:
                self.lib_save()
        self.send("quit")
        self.engine.join(timeout=1.0)
        self.piano.shutdown()
        self.save()
        try:
            ctypes.WinDLL("winmm").timeEndPeriod(1)
        except Exception:
            pass
        self.root.destroy()

    # ---- atualização da tela (só a thread da janela mexe nos widgets)
    def poll(self):
        try:
            while True:
                msg = self.ui_q.get_nowait()
                kind = msg[0]
                if kind == "light":
                    self.piano.sheet_light(msg[1], msg[2])
                elif kind == "state":
                    self.apply_state(msg[1])
                elif kind == "piano_deps":
                    self.piano.init_audio()
                elif kind == "piano_bank":
                    self.piano.on_bank_ready(msg[1])
                elif kind == "piano_error":
                    self.piano.fail(msg[1])
                elif kind == "piano_global":
                    self.piano.alternar_global()
        except queue.Empty:
            pass
        self.root.after(8, self.poll)

    def show_status(self):
        st = self.last["status"] if self.last else "EMPTY"
        if self.dirty and st not in ("PAUSED", "AUTO ▶", "CLICK GAME"):
            st = "NOT LOADED"
        bg, fg = STATUS_COLORS[st]
        self.status.config(text=st, bg=bg, fg=fg)

    def apply_state(self, d):
        self.last = d
        self.prog_txt.config(text=f"{d['done']} / {d['total']}  ·  {d['pct']}%")
        self.bar.coords(self.bar_rect, 0, 0, 440 * d["pct"] / 100, 6)
        self.now.config(text=d["now"])
        self.prev.config(text="  ".join(d["prev"]) or "—")
        self.next.config(text="  ".join(d["next"]) or "—")
        self.steps_lbl.config(text=f"{d['total']} STEPS")
        self.show_status()
        self.editor.tag_remove("cur", "1.0", "end")
        if d["sel"] and not self.dirty:
            a, b = f"1.0+{d['sel'][0]}c", f"1.0+{d['sel'][1]}c"
            self.editor.tag_add("cur", a, b)
            self.editor.see(a)

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    App().run()
