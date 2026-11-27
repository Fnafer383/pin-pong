import socket
import json
import os
import random
from array import array
from collections import deque
from threading import Thread

from pygame import *
import math  # має бути ПІСЛЯ pygame

# --- НАЛАШТУВАННЯ ---
WIDTH, HEIGHT = 800, 600
mixer.pre_init(44100, -16, 1, 512)
init()
screen = display.set_mode((WIDTH, HEIGHT))
canvas = Surface((WIDTH, HEIGHT))
clock = time.Clock()
display.set_caption("Пінг-Понг")

# Стани
STATE_MENU = "menu"
STATE_SETTINGS = "settings"
STATE_LOBBY = "lobby"
STATE_PLAYING = "playing"
STATE_GAME_OVER = "game_over"

state = STATE_MENU
difficulty = "medium"  # easy / medium / hard
DIFFICULTY_LABELS = {
    "easy": "Легка",
    "medium": "Середня",
    "hard": "Складна",
}
DIFFICULTY_LIST = ["easy", "medium", "hard"]

# Мережа
my_id = None
client = None
buffer = ""
game_state = {}
connected = False
receive_thread = None
game_over_flag = False

# --- ШРИФТИ ---
font_title = font.Font(None, 90)
font_win = font.Font(None, 64)
font_main = font.Font(None, 40)
font_small = font.Font(None, 28)
font_tiny = font.Font(None, 22)

# --- ЗВУКИ ---
SAMPLE_RATE = 44100
_init = mixer.get_init()
CHANNELS = _init[2] if _init else 1


def make_sound(notes, volume=0.5):
    data = array("h")
    for f0, f1, dur in notes:
        n = int(SAMPLE_RATE * dur)
        phase = 0.0
        for i in range(n):
            k = i / n
            f = f0 + (f1 - f0) * k
            phase += 2 * math.pi * f / SAMPLE_RATE
            env = (1 - k) ** 1.5 * min(1, i / 200)
            val = int(math.sin(phase) * env * volume * 32767)
            for _ in range(CHANNELS):
                data.append(val)
    return mixer.Sound(buffer=data.tobytes())


def make_music_loop(duration=8.0, volume=0.18):
    notes = [
        (220, 220, 0.4),
        (277, 277, 0.4),
        (330, 330, 0.4),
        (440, 370, 0.6),
        (330, 330, 0.3),
        (277, 277, 0.3),
        (220, 196, 0.5),
        (196, 220, 0.5),
        (247, 247, 0.35),
        (294, 294, 0.35),
        (370, 330, 0.5),
        (294, 247, 0.4),
        (220, 220, 0.6),
    ]
    total = sum(n[2] for n in notes)
    scale = duration / total
    scaled = [(f0, f1, d * scale) for f0, f1, d in notes]
    return make_sound(scaled, volume)


def load_sound(name, fallback):
    if os.path.exists(name):
        return mixer.Sound(name)
    return fallback


snd_wall = load_sound("wall_hit.wav", make_sound([(260, 200, 0.09)], 0.5))
snd_platform = load_sound(
    "platform_hit.wav", make_sound([(520, 760, 0.12), (900, 600, 0.05)], 0.5)
)
snd_score = make_sound([(400, 800, 0.25)], 0.5)
snd_beep = make_sound([(880, 880, 0.12)], 0.4)
snd_win = make_sound(
    [(523, 523, 0.12), (659, 659, 0.12), (784, 784, 0.12), (1047, 1047, 0.3)], 0.5
)
snd_lose = make_sound([(400, 400, 0.18), (330, 330, 0.18), (262, 200, 0.4)], 0.5)
snd_click = make_sound([(600, 900, 0.06)], 0.35)
snd_music = make_music_loop(10.0, 0.15)

muted = False
music_playing = False


def play(snd):
    if not muted and snd:
        snd.play()


def start_music():
    global music_playing
    if not muted and not music_playing:
        snd_music.play(loops=-1)
        music_playing = True


def stop_music():
    global music_playing
    snd_music.stop()
    music_playing = False


def toggle_mute():
    global muted, music_playing
    muted = not muted
    if muted:
        stop_music()
    else:
        if state in (STATE_MENU, STATE_SETTINGS, STATE_LOBBY, STATE_PLAYING):
            start_music()


# --- ФОН ---
def make_background():
    surf = Surface((WIDTH, HEIGHT))
    for y in range(HEIGHT):
        k = y / HEIGHT
        draw.line(
            surf,
            (int(8 + 20 * k), int(6 + 6 * k), int(28 + 30 * k)),
            (0, y),
            (WIDTH, y),
        )

    glow = Surface((WIDTH, HEIGHT), SRCALPHA)
    for x in range(0, WIDTH, 40):
        draw.line(glow, (80, 90, 200, 28), (x, 0), (x, HEIGHT))
    for y in range(0, HEIGHT, 40):
        draw.line(glow, (80, 90, 200, 28), (0, y), (WIDTH, y))
    for w, a in ((10, 25), (6, 50), (2, 220)):
        draw.line(glow, (0, 220, 255, a), (0, 2), (WIDTH, 2), w)
        draw.line(glow, (255, 60, 220, a), (0, HEIGHT - 3), (WIDTH, HEIGHT - 3), w)
    for w, a in ((10, 25), (6, 50), (2, 200)):
        draw.circle(glow, (120, 160, 255, a), (WIDTH // 2, HEIGHT // 2), 70, w)
    for y in range(0, HEIGHT, 36):
        draw.rect(
            glow, (120, 160, 255, 150), (WIDTH // 2 - 2, y, 4, 18), border_radius=2
        )
    surf.blit(glow, (0, 0))

    vig = Surface((WIDTH, HEIGHT), SRCALPHA)
    for i in range(80):
        a = int(120 * (1 - i / 80) ** 2)
        draw.rect(vig, (0, 0, 0, a), (i, i, WIDTH - 2 * i, HEIGHT - 2 * i), 1)
    surf.blit(vig, (0, 0))
    return surf


bg_img = None
if os.path.exists("background.png"):
    bg_img = transform.scale(image.load("background.png").convert(), (WIDTH, HEIGHT))
else:
    bg_img = make_background()

ball_img = None
if os.path.exists("ball.png"):
    ball_img = transform.scale(image.load("ball.png").convert_alpha(), (26, 26))

stars = [
    [
        random.randint(0, WIDTH),
        random.randint(0, HEIGHT),
        random.uniform(0.2, 0.8),
        random.randint(1, 2),
    ]
    for _ in range(50)
]

# --- ЕФЕКТИ ---
trail = deque(maxlen=14)
particles = []
ball_rx, ball_ry = WIDTH // 2, HEIGHT // 2
ball_vx, ball_vy = 0.0, 0.0
spin = 0.0
squash = 0.0
shake = 0.0
flash = {0: 0.0, 1: 0.0}
last_scores = [0, 0]
last_countdown = 0
last_sound_time = 0
you_winner = None
menu_message = ""
menu_message_timer = 0


def spawn_particles(x, y, color, count=14):
    for _ in range(count):
        ang = random.uniform(0, 2 * math.pi)
        spd = random.uniform(1, 5)
        particles.append(
            [
                x,
                y,
                math.cos(ang) * spd,
                math.sin(ang) * spd,
                random.randint(15, 30),
                color,
            ]
        )


def draw_ball(surf, x, y):
    speed = math.hypot(ball_vx, ball_vy)
    stretch = min(0.6, speed / 40)
    w = 12 * (1 + stretch) * (1 - 0.35 * squash)
    h = 12 * (1 - stretch * 0.4) * (1 + 0.45 * squash)
    angle = -math.degrees(math.atan2(ball_vy, ball_vx)) if speed > 0.5 else 0
    size = 60
    tmp = Surface((size, size), SRCALPHA)
    if ball_img:
        img = transform.rotate(ball_img, spin)
        tmp.blit(img, img.get_rect(center=(size // 2, size // 2)))
    else:
        draw.ellipse(
            tmp, (255, 255, 255), (size // 2 - w, size // 2 - h, w * 2, h * 2)
        )
        draw.ellipse(
            tmp,
            (180, 220, 255),
            (size // 2 - w * 0.5, size // 2 - h * 0.7, w * 0.6, h * 0.5),
        )
    if not ball_img:
        tmp = transform.rotate(tmp, angle)
    surf.blit(tmp, tmp.get_rect(center=(x, y)))


# --- МЕРЕЖА ---
def disconnect():
    global client, connected, my_id, game_state, receive_thread, game_over_flag
    game_over_flag = True
    if client:
        try:
            client.send(b"LEAVE\n")
            client.close()
        except Exception:
            pass
    client = None
    connected = False
    my_id = None
    game_state = {}
    receive_thread = None


def connect_to_server():
    global client, my_id, buffer, game_state, connected, game_over_flag, receive_thread
    disconnect()
    game_over_flag = False
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(3.0)
        sock.connect(("localhost", 8080))
        sock.settimeout(None)
        raw = sock.recv(32).decode().strip()
        if raw == "FULL":
            return False, "Сервер повний"
        my_id = int(raw)
        client = sock
        buffer = ""
        game_state = {}
        connected = True
        receive_thread = Thread(target=receive_loop, daemon=True)
        receive_thread.start()
        send_cmd(f"DIFFICULTY:{difficulty}")
        return True, None
    except Exception as e:
        return False, str(e)


def send_cmd(cmd):
    if client and connected:
        try:
            client.send((cmd + "\n").encode())
        except Exception:
            pass


def receive_loop():
    global buffer, game_state, connected
    while not game_over_flag and client:
        try:
            data = client.recv(2048).decode()
            if not data:
                break
            buffer += data
            while "\n" in buffer:
                packet, buffer = buffer.split("\n", 1)
                if packet.strip():
                    try:
                        game_state = json.loads(packet)
                    except json.JSONDecodeError:
                        pass
        except Exception:
            break
    connected = False
    game_state = {}


# --- UI ---
def draw_text_center(surf, text, fnt, color, y, x=None):
    t = fnt.render(text, True, color)
    r = t.get_rect(center=(x if x is not None else WIDTH // 2, y))
    surf.blit(t, r)
    return r


def draw_button(surf, text, y, selected=False, width=320):
    color = (0, 255, 200) if selected else (180, 180, 220)
    bg_color = (0, 80, 100, 180) if selected else (20, 20, 50, 160)
    btn = Surface((width, 50), SRCALPHA)
    draw.rect(btn, bg_color, (0, 0, width, 50), border_radius=12)
    draw.rect(btn, color, (0, 0, width, 50), 2, border_radius=12)
    t = font_main.render(text, True, color)
    btn.blit(t, t.get_rect(center=(width // 2, 25)))
    x = (WIDTH - width) // 2
    surf.blit(btn, (x, y))
    return Rect(x, y, width, 50)


def draw_stars(surf):
    for s in stars:
        s[1] -= s[2]
        if s[1] < 0:
            s[1] = HEIGHT
            s[0] = random.randint(0, WIDTH)
        c = 90 + int(s[2] * 120)
        draw.circle(surf, (c, c, 255), (int(s[0]), int(s[1])), s[3])


def draw_menu():
    canvas.blit(bg_img, (0, 0))
    draw_stars(canvas)

    draw_text_center(canvas, "ПІНГ-ПОНГ", font_title, (0, 255, 255), 120)
    draw_text_center(canvas, "Неонова арена", font_small, (180, 140, 255), 175)

    players = game_state.get("players_connected", 0) if connected else 0
    if not connected or players == 0:
        status = "Гравців немає"
        status_color = (255, 120, 120)
    elif players == 1:
        status = "Один гравець онлайн — чекаємо другого"
        status_color = (255, 220, 100)
    else:
        status = "Два гравці онлайн"
        status_color = (100, 255, 150)

    draw_text_center(canvas, status, font_small, status_color, 220)

    btns = {}
    btns["play"] = draw_button(canvas, "Грати", 280)
    btns["settings"] = draw_button(canvas, "Налаштування", 350)
    btns["quit"] = draw_button(canvas, "Вихід", 420)

    draw_text_center(
        canvas,
        f"Складність: {DIFFICULTY_LABELS[difficulty]}   |   M — звук",
        font_tiny,
        (140, 140, 180),
        HEIGHT - 30,
    )

    if menu_message and time.get_ticks() < menu_message_timer:
        draw_text_center(canvas, menu_message, font_small, (255, 200, 80), 500)

    return btns


def draw_settings():
    canvas.blit(bg_img, (0, 0))
    draw_stars(canvas)

    draw_text_center(canvas, "НАЛАШТУВАННЯ", font_win, (0, 255, 255), 80)
    draw_text_center(
        canvas, "Рівень складності (швидкість м'яча)", font_small, (180, 180, 220), 140
    )

    btns = {}
    y = 200
    for d in DIFFICULTY_LIST:
        label = DIFFICULTY_LABELS[d]
        selected = difficulty == d
        btns[d] = draw_button(canvas, label, y, selected=selected)
        y += 70

    btns["back"] = draw_button(canvas, "Назад", y + 20)

    draw_text_center(
        canvas,
        "Легка — повільно   |   Середня — нормально   |   Складна — швидко",
        font_tiny,
        (140, 140, 180),
        HEIGHT - 40,
    )
    return btns


def draw_lobby():
    canvas.blit(bg_img, (0, 0))
    draw_stars(canvas)

    draw_text_center(canvas, "ЛОБІ", font_win, (0, 255, 255), 80)

    players = game_state.get("players_connected", 0)
    other_diff = game_state.get("other_difficulty")
    match = game_state.get("difficulties_match", False)

    if players < 2:
        draw_text_center(
            canvas, "Очікування другого гравця...", font_main, (255, 220, 100), 180
        )
        draw_text_center(
            canvas,
            "Гравців немає" if players == 0 else "1 / 2 гравців",
            font_small,
            (200, 200, 220),
            230,
        )
    else:
        draw_text_center(canvas, "Обидва гравці на місці!", font_main, (100, 255, 150), 160)

        my_label = DIFFICULTY_LABELS.get(difficulty, difficulty)
        draw_text_center(
            canvas, f"Твоя складність: {my_label}", font_small, (200, 220, 255), 220
        )

        if other_diff:
            other_label = DIFFICULTY_LABELS.get(other_diff, other_diff)
            if match:
                draw_text_center(
                    canvas,
                    f"Складність суперника: {other_label} ✓",
                    font_small,
                    (100, 255, 150),
                    260,
                )
                draw_text_center(
                    canvas,
                    "Натисни «Готовий», коли будеш готовий грати",
                    font_small,
                    (180, 180, 220),
                    310,
                )
            else:
                draw_text_center(
                    canvas,
                    f"Складність суперника: {other_label}",
                    font_small,
                    (255, 120, 120),
                    260,
                )
                draw_text_center(
                    canvas,
                    "Складності мають бути однаковими!",
                    font_main,
                    (255, 180, 80),
                    310,
                )
                draw_text_center(
                    canvas,
                    "Зміни складність у налаштуваннях або попроси суперника",
                    font_tiny,
                    (200, 180, 140),
                    350,
                )
        else:
            draw_text_center(
                canvas,
                "Суперник ще не вибрав складність...",
                font_small,
                (255, 220, 100),
                260,
            )

    btns = {}
    if players >= 2 and match:
        btns["ready"] = draw_button(canvas, "Готовий!", 400)
    btns["settings"] = draw_button(canvas, "Змінити складність", 470)
    btns["back"] = draw_button(canvas, "В меню", 540)

    return btns


def draw_game_over_screen():
    screen.fill((15, 15, 30))
    if you_winner:
        text = "Ти переміг!"
        color = (255, 215, 0)
    else:
        text = "Ти програв!"
        color = (255, 100, 120)

    draw_text_center(screen, text, font_win, color, HEIGHT // 2 - 40)
    draw_text_center(
        screen,
        "Натисни будь-яку клавішу — в меню",
        font_small,
        (180, 180, 200),
        HEIGHT // 2 + 50,
    )
    draw_text_center(
        screen,
        "або K для рестарту (якщо суперник ще тут)",
        font_tiny,
        (120, 120, 150),
        HEIGHT // 2 + 90,
    )


# --- ГОЛОВНИЙ ЦИКЛ ---
menu_btns = {}
settings_btns = {}
lobby_btns = {}
start_music()

running = True
while running:
    now = time.get_ticks()
    for e in event.get():
        if e.type == QUIT:
            running = False
        if e.type == KEYDOWN:
            if e.key == K_m:
                toggle_mute()
                play(snd_click)
            if e.key == K_ESCAPE:
                if state == STATE_SETTINGS:
                    state = STATE_MENU if not connected else STATE_LOBBY
                elif state == STATE_LOBBY:
                    disconnect()
                    state = STATE_MENU
                elif state == STATE_GAME_OVER:
                    disconnect()
                    state = STATE_MENU
                    you_winner = None

            if state == STATE_GAME_OVER:
                if e.key == K_k:
                    send_cmd("RESTART")
                    send_cmd(f"DIFFICULTY:{difficulty}")
                    send_cmd("READY")
                    you_winner = None
                    state = STATE_LOBBY
                    trail.clear()
                    particles.clear()
                else:
                    disconnect()
                    state = STATE_MENU
                    you_winner = None

        if e.type == MOUSEBUTTONDOWN and e.button == 1:
            mx, my = e.pos
            if state == STATE_MENU:
                if menu_btns.get("play") and menu_btns["play"].collidepoint(mx, my):
                    play(snd_click)
                    ok, err = connect_to_server()
                    if ok:
                        state = STATE_LOBBY
                        menu_message = ""
                    else:
                        menu_message = f"Не вдалося підключитись: {err}"
                        menu_message_timer = now + 3000
                elif menu_btns.get("settings") and menu_btns["settings"].collidepoint(mx, my):
                    play(snd_click)
                    state = STATE_SETTINGS
                elif menu_btns.get("quit") and menu_btns["quit"].collidepoint(mx, my):
                    running = False

            elif state == STATE_SETTINGS:
                for d in DIFFICULTY_LIST:
                    if settings_btns.get(d) and settings_btns[d].collidepoint(mx, my):
                        play(snd_click)
                        difficulty = d
                        if connected:
                            send_cmd(f"DIFFICULTY:{difficulty}")
                if settings_btns.get("back") and settings_btns["back"].collidepoint(mx, my):
                    play(snd_click)
                    state = STATE_MENU if not connected else STATE_LOBBY

            elif state == STATE_LOBBY:
                if lobby_btns.get("ready") and lobby_btns["ready"].collidepoint(mx, my):
                    play(snd_click)
                    send_cmd(f"DIFFICULTY:{difficulty}")
                    send_cmd("READY")
                elif lobby_btns.get("settings") and lobby_btns["settings"].collidepoint(mx, my):
                    play(snd_click)
                    state = STATE_SETTINGS
                elif lobby_btns.get("back") and lobby_btns["back"].collidepoint(mx, my):
                    play(snd_click)
                    disconnect()
                    state = STATE_MENU

    # --- СТАНИ ---
    if state == STATE_MENU:
        menu_btns = draw_menu()
        screen.blit(canvas, (0, 0))
        display.update()
        clock.tick(60)
        continue

    if state == STATE_SETTINGS:
        settings_btns = draw_settings()
        screen.blit(canvas, (0, 0))
        display.update()
        clock.tick(60)
        continue

    if state == STATE_LOBBY:
        if game_state.get("game_started") and game_state.get("countdown", 0) >= 0:
            state = STATE_PLAYING
            you_winner = None
            last_scores = list(game_state.get("scores", [0, 0]))
            trail.clear()
            particles.clear()
            ball_rx = game_state.get("ball", {}).get("x", WIDTH // 2)
            ball_ry = game_state.get("ball", {}).get("y", HEIGHT // 2)
            continue

        if not connected:
            state = STATE_MENU
            menu_message = "З'єднання втрачено"
            menu_message_timer = now + 2500
            continue

        lobby_btns = draw_lobby()
        screen.blit(canvas, (0, 0))
        display.update()
        clock.tick(60)
        continue

    if state == STATE_GAME_OVER:
        draw_game_over_screen()
        display.update()
        clock.tick(60)
        continue

    # ========== ГРА ==========
    if state == STATE_PLAYING:
        if not connected:
            state = STATE_MENU
            continue

        if game_state.get("winner") is not None:
            if you_winner is None:
                you_winner = game_state["winner"] == my_id
                play(snd_win if you_winner else snd_lose)
            state = STATE_GAME_OVER
            continue

        cd = game_state.get("countdown", 0)
        if cd > 0:
            if cd != last_countdown:
                play(snd_beep)
            last_countdown = cd
            canvas.blit(bg_img, (0, 0))
            draw_stars(canvas)
            txt = font_win.render(str(cd), True, (255, 255, 255))
            canvas.blit(txt, txt.get_rect(center=(WIDTH // 2, HEIGHT // 2)))
            screen.blit(canvas, (0, 0))
            display.update()
            clock.tick(60)
            continue
        last_countdown = 0

        if game_state:
            canvas.blit(bg_img, (0, 0))
            draw_stars(canvas)

            bx = game_state["ball"]["x"]
            by = game_state["ball"]["y"]
            prev_x, prev_y = ball_rx, ball_ry
            if math.hypot(bx - ball_rx, by - ball_ry) > 150:
                ball_rx, ball_ry = bx, by
                trail.clear()
            else:
                ball_rx += (bx - ball_rx) * 0.6
                ball_ry += (by - ball_ry) * 0.6
            ball_vx = ball_vx * 0.5 + (ball_rx - prev_x) * 0.5
            ball_vy = ball_vy * 0.5 + (ball_ry - prev_y) * 0.5
            spin += ball_vx * 2 + ball_vy
            trail.append((ball_rx, ball_ry))

            sound_event = game_state.get("sound_event")
            if sound_event and now - last_sound_time > 80:
                last_sound_time = now
                if sound_event == "wall_hit":
                    play(snd_wall)
                    spawn_particles(ball_rx, ball_ry, (120, 200, 255), 8)
                    squash = 0.7
                    shake = max(shake, 2)
                elif sound_event == "platform_hit":
                    play(snd_platform)
                    side = 0 if ball_rx < WIDTH // 2 else 1
                    flash[side] = 1.0
                    spawn_particles(
                        ball_rx,
                        ball_ry,
                        (0, 255, 120) if side == 0 else (255, 80, 255),
                        18,
                    )
                    squash = 1.0
                    shake = max(shake, 5)

            sc = game_state.get("scores", [0, 0])
            if sc != last_scores:
                if sum(sc) > sum(last_scores):
                    play(snd_score)
                    shake = 10
                last_scores = list(sc)

            for i, (tx, ty) in enumerate(trail):
                k = (i + 1) / len(trail)
                r = max(1, int(9 * k))
                ts = Surface((r * 2, r * 2), SRCALPHA)
                draw.circle(ts, (150, 200, 255, int(90 * k)), (r, r), r)
                canvas.blit(ts, (tx - r, ty - r))

            for pid, color, px in (
                (0, (0, 255, 0), 20),
                (1, (255, 0, 255), WIDTH - 40),
            ):
                py = game_state["paddles"][str(pid)]
                g = int(40 + 120 * flash[pid])
                gs = Surface((60, 140), SRCALPHA)
                draw.rect(gs, (*color, g), (0, 0, 60, 140), border_radius=14)
                canvas.blit(gs, (px - 20, py - 20))
                draw.rect(canvas, color, (px, py, 20, 100), border_radius=6)
                flash[pid] = max(0, flash[pid] - 0.06)

            draw.ellipse(canvas, (0, 0, 0), (ball_rx - 10, ball_ry + 12, 20, 6))
            draw_ball(canvas, ball_rx, ball_ry)
            squash = max(0, squash - 0.08)

            for p in particles[:]:
                p[0] += p[2]
                p[1] += p[3]
                p[3] += 0.1
                p[4] -= 1
                if p[4] <= 0:
                    particles.remove(p)
                    continue
                draw.circle(canvas, p[5], (int(p[0]), int(p[1])), max(1, p[4] // 8))

            score_text = font_main.render(f"{sc[0]} : {sc[1]}", True, (255, 255, 255))
            canvas.blit(score_text, score_text.get_rect(center=(WIDTH // 2, 30)))

            diff_label = DIFFICULTY_LABELS.get(difficulty, "")
            hint = font_small.render(
                f"W/S — рух   M — звук {'(вимк)' if muted else '(увімк)'}   [{diff_label}]",
                True,
                (150, 150, 190),
            )
            canvas.blit(hint, (10, HEIGHT - 24))

            ox = random.randint(-int(shake), int(shake)) if shake >= 1 else 0
            oy = random.randint(-int(shake), int(shake)) if shake >= 1 else 0
            shake *= 0.85
            screen.fill((0, 0, 0))
            screen.blit(canvas, (ox, oy))
        else:
            screen.fill((20, 20, 40))
            waiting_text = font_main.render("Очікування...", True, (255, 255, 255))
            screen.blit(
                waiting_text, waiting_text.get_rect(center=(WIDTH // 2, HEIGHT // 2))
            )

        display.update()
        clock.tick(60)

        keys = key.get_pressed()
        try:
            if keys[K_w]:
                send_cmd("UP")
            elif keys[K_s]:
                send_cmd("DOWN")
        except Exception:
            pass

disconnect()
stop_music()
quit()