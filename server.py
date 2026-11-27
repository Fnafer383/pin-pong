import socket
import json
import threading
import time
import random

WIDTH, HEIGHT = 800, 600
PADDLE_SPEED = 10
COUNTDOWN_START = 3

DIFFICULTY_SPEEDS = {
    "easy": 4.0,
    "medium": 6.5,
    "hard": 9.5,
}

DIFFICULTY_NAMES = {
    "easy": "Легка",
    "medium": "Середня",
    "hard": "Складна",
}


class GameServer:
    def __init__(self, host="localhost", port=8080):
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind((host, port))
        self.server.listen(2)
        print("🎮 Server started on", host, port)

        self.clients = {0: None, 1: None}
        self.connected = {0: False, 1: False}
        self.difficulties = {0: None, 1: None}
        self.ready = {0: False, 1: False}
        self.lock = threading.Lock()
        self.reset_game_state()
        self.sound_event = None
        self.ball_speed = DIFFICULTY_SPEEDS["medium"]
        self.running_game = False

    def reset_game_state(self):
        self.paddles = {0: 250, 1: 250}
        self.scores = [0, 0]
        self.ball = {"x": WIDTH // 2, "y": HEIGHT // 2, "vx": 0, "vy": 0}
        self.countdown = COUNTDOWN_START
        self.game_over = False
        self.winner = None
        self.sound_event = None
        self.running_game = False

    def get_other_difficulty(self, pid):
        return self.difficulties.get(1 - pid)

    def build_state(self, for_pid=None):
        other_diff = self.get_other_difficulty(for_pid) if for_pid is not None else None
        players_count = sum(1 for c in self.connected.values() if c)
        return {
            "paddles": {str(k): v for k, v in self.paddles.items()},
            "ball": self.ball,
            "scores": self.scores,
            "countdown": max(self.countdown, 0) if self.running_game else 0,
            "winner": self.winner if self.game_over else None,
            "sound_event": self.sound_event,
            "players_connected": players_count,
            "my_difficulty": self.difficulties.get(for_pid) if for_pid is not None else None,
            "other_difficulty": other_diff,
            "difficulties_match": (
                self.difficulties[0] is not None
                and self.difficulties[0] == self.difficulties[1]
            ),
            "game_started": self.running_game,
            "ready": dict(self.ready),
        }

    def broadcast_state(self):
        for pid, conn in self.clients.items():
            if conn and self.connected[pid]:
                try:
                    data = json.dumps(self.build_state(for_pid=pid)) + "\n"
                    conn.sendall(data.encode())
                except Exception:
                    self.connected[pid] = False

    def handle_client(self, pid):
        conn = self.clients[pid]
        buffer = ""
        try:
            while True:
                data = conn.recv(256).decode()
                if not data:
                    break
                buffer += data
                while True:
                    if "\n" in buffer:
                        packet, buffer = buffer.split("\n", 1)
                    else:
                        packet = buffer.strip()
                        buffer = ""
                    packet = packet.strip()
                    if not packet:
                        break
                    with self.lock:
                        if packet == "UP":
                            self.paddles[pid] = max(60, self.paddles[pid] - PADDLE_SPEED)
                        elif packet == "DOWN":
                            self.paddles[pid] = min(HEIGHT - 160, self.paddles[pid] + PADDLE_SPEED)
                        elif packet.startswith("DIFFICULTY:"):
                            diff = packet.split(":", 1)[1].strip().lower()
                            if diff in DIFFICULTY_SPEEDS:
                                self.difficulties[pid] = diff
                                print(f"Гравець {pid} вибрав складність: {diff}")
                        elif packet == "READY":
                            self.ready[pid] = True
                            print(f"Гравець {pid} готовий")
                        elif packet == "RESTART":
                            self.ready[pid] = False
                            if self.game_over:
                                self.game_over = False
                                self.winner = None
                                self.running_game = False
                            print(f"Гравець {pid} хоче рестарт")
                        elif packet == "LEAVE":
                            self.ready[pid] = False
                            self.difficulties[pid] = None
                            if not self.running_game:
                                self.game_over = False
                                self.winner = None
                    break
        except Exception as e:
            print(f"Помилка клієнта {pid}: {e}")
        finally:
            with self.lock:
                self.connected[pid] = False
                self.ready[pid] = False
                self.difficulties[pid] = None
                if self.running_game and not self.game_over:
                    self.game_over = True
                    self.winner = 1 - pid
                    print(f"Гравець {pid} відключився. Переміг гравець {1 - pid}.")
                try:
                    conn.close()
                except Exception:
                    pass
                self.clients[pid] = None
                print(f"Гравець {pid} відключився")

    def reset_ball(self, direction=None):
        speed = self.ball_speed
        vx = speed * (direction if direction else random.choice([-1, 1]))
        vy = speed * random.uniform(-0.8, 0.8)
        if abs(vy) < 1.5:
            vy = 1.5 * (1 if vy >= 0 else -1)
        self.ball = {"x": WIDTH // 2, "y": HEIGHT // 2, "vx": vx, "vy": vy}

    def ball_logic(self):
        self.countdown = COUNTDOWN_START
        while self.countdown > 0 and self.running_game and not self.game_over:
            time.sleep(1)
            with self.lock:
                self.countdown -= 1
                self.broadcast_state()

        self.reset_ball()

        while self.running_game and not self.game_over:
            with self.lock:
                if not all(self.connected.values()):
                    self.game_over = True
                    self.winner = 0 if self.connected[0] else 1
                    break

                self.ball["x"] += self.ball["vx"]
                self.ball["y"] += self.ball["vy"]

                if self.ball["y"] <= 30:
                    self.ball["y"] = 30
                    self.ball["vy"] *= -1
                    self.sound_event = "wall_hit"
                elif self.ball["y"] >= HEIGHT - 30:
                    self.ball["y"] = HEIGHT - 30
                    self.ball["vy"] *= -1
                    self.sound_event = "wall_hit"

                if self.ball["vx"] < 0 and self.ball["x"] <= 40:
                    py = self.paddles[0]
                    if py <= self.ball["y"] <= py + 100:
                        self.ball["x"] = 40
                        self.ball["vx"] = abs(self.ball["vx"])
                        offset = (self.ball["y"] - (py + 50)) / 50
                        self.ball["vy"] += offset * 2
                        self.sound_event = "platform_hit"
                elif self.ball["vx"] > 0 and self.ball["x"] >= WIDTH - 40:
                    py = self.paddles[1]
                    if py <= self.ball["y"] <= py + 100:
                        self.ball["x"] = WIDTH - 40
                        self.ball["vx"] = -abs(self.ball["vx"])
                        offset = (self.ball["y"] - (py + 50)) / 50
                        self.ball["vy"] += offset * 2
                        self.sound_event = "platform_hit"

                max_vy = self.ball_speed * 1.4
                self.ball["vy"] = max(-max_vy, min(max_vy, self.ball["vy"]))

                if self.ball["x"] < 0:
                    self.scores[1] += 1
                    self.reset_ball(direction=1)
                elif self.ball["x"] > WIDTH:
                    self.scores[0] += 1
                    self.reset_ball(direction=-1)

                if self.scores[0] >= 10:
                    self.game_over = True
                    self.winner = 0
                elif self.scores[1] >= 10:
                    self.game_over = True
                    self.winner = 1

                self.broadcast_state()
                self.sound_event = None

            time.sleep(0.016)

        self.running_game = False
        self.broadcast_state()
        print(f"Гра закінчена. Переможець: {self.winner}")

    def accept_loop(self):
        while True:
            try:
                conn, addr = self.server.accept()
                print(f"Нове підключення від {addr}")
                with self.lock:
                    free_pid = None
                    for pid in [0, 1]:
                        if not self.connected[pid]:
                            free_pid = pid
                            break
                    if free_pid is None:
                        conn.sendall(b"FULL\n")
                        conn.close()
                        continue

                    self.clients[free_pid] = conn
                    self.connected[free_pid] = True
                    self.difficulties[free_pid] = None
                    self.ready[free_pid] = False
                    conn.sendall((str(free_pid) + "\n").encode())
                    print(f"Гравець {free_pid} приєднався")
                    threading.Thread(
                        target=self.handle_client, args=(free_pid,), daemon=True
                    ).start()
            except Exception as e:
                print("Accept error:", e)
                time.sleep(0.5)

    def lobby_loop(self):
        while True:
            time.sleep(0.2)
            with self.lock:
                both = self.connected[0] and self.connected[1]
                same_diff = (
                    self.difficulties[0] is not None
                    and self.difficulties[0] == self.difficulties[1]
                )
                both_ready = self.ready[0] and self.ready[1]

                # Рестарт дозволений навіть після game_over
                if both and same_diff and both_ready and not self.running_game:
                    diff = self.difficulties[0]
                    self.ball_speed = DIFFICULTY_SPEEDS[diff]
                    print(f"Старт гри! Складність: {diff}, швидкість: {self.ball_speed}")
                    self.reset_game_state()
                    self.running_game = True
                    self.ready = {0: False, 1: False}
                    threading.Thread(target=self.ball_logic, daemon=True).start()

                self.broadcast_state()

    def run(self):
        threading.Thread(target=self.accept_loop, daemon=True).start()
        threading.Thread(target=self.lobby_loop, daemon=True).start()
        print("Сервер працює. Очікуємо гравців...")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            print("Сервер зупинено")
            self.server.close()


if __name__ == "__main__":
    GameServer().run()