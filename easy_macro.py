#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
EasyMacro —— 一个简易的键鼠录制/回放小程序（类似按键精灵）

功能：
  1. 录制：记录你的鼠标点击位置、键盘按下动作，以及动作之间的时间间隔
  2. 回放：按原节奏自动重放录制好的操作
  3. 保存/加载：把脚本存成 JSON 文件，随时读取再用
  4. 循环回放：可设置重复次数
  5. 紧急停止：回放时随时按 ESC 立即中止，防止失控

依赖：
  pip install pynput

运行：
  python easy_macro.py

说明：
  - GUI 基于 tkinter（Python 自带，无需额外安装）
  - 录制/回放的鼠标坐标使用「相对屏幕绝对坐标」
  - Linux 下若提示无显示，需要在有图形界面的桌面环境中运行
"""

import json
import os
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

try:
    from pynput.mouse import Controller as MouseController, Listener as MouseListener
    from pynput.keyboard import Controller as KeyboardController, Listener as KeyboardListener
    from pynput.keyboard import Key, KeyCode
except ImportError:
    raise SystemExit("缺少依赖 pynput，请先运行：pip install pynput")


class EasyMacro:
    def __init__(self, root):
        self.root = root
        self.root.title("EasyMacro 简易键鼠录制器")
        self.root.resizable(False, False)

        # ---- 状态 ----
        self.recording = False          # 是否正在录制
        self.playing = False            # 是否正在回放
        self.events = []                # 录制到的事件列表
        self._last_ts = None            # 上一个事件的时间戳
        self._stop_flag = False         # 回放停止标志

        self.mouse = MouseController()
        self.keyboard = KeyboardController()
        self.mouse_listener = None
        self.key_listener = None

        self._build_ui()
        self._bind_hotkeys()

    # ------------------------------------------------------------------
    # 界面
    # ------------------------------------------------------------------
    def _build_ui(self):
        pad = {"padx": 6, "pady": 4}

        ctrl = ttk.LabelFrame(self.root, text="控制")
        ctrl.grid(row=0, column=0, columnspan=2, sticky="ew", **pad)

        self.btn_record = ttk.Button(ctrl, text="● 开始录制", command=self.toggle_record)
        self.btn_record.grid(row=0, column=0, **pad)
        self.btn_play = ttk.Button(ctrl, text="▶ 回放一次", command=lambda: self.start_play(1))
        self.btn_play.grid(row=0, column=1, **pad)
        self.btn_loop = ttk.Button(ctrl, text="🔁 循环回放", command=self.ask_loop)
        self.btn_loop.grid(row=0, column=2, **pad)
        self.btn_stop = ttk.Button(ctrl, text="■ 停止", command=self.stop_all)
        self.btn_stop.grid(row=0, column=3, **pad)

        opt = ttk.LabelFrame(self.root, text="选项")
        opt.grid(row=1, column=0, columnspan=2, sticky="ew", **pad)

        ttk.Label(opt, text="回放速度倍率：").grid(row=0, column=0, **pad)
        self.speed_var = tk.DoubleVar(value=1.0)
        ttk.Spinbox(opt, from_=0.2, to=5.0, increment=0.1,
                    textvariable=self.speed_var, width=6).grid(row=0, column=1, **pad)
        self.record_mouse_move = tk.BooleanVar(value=False)
        ttk.Checkbutton(opt, text="录制鼠标移动（会产生大量事件）",
                        variable=self.record_mouse_move).grid(row=0, column=2, columnspan=2, sticky="w", **pad)

        filebox = ttk.LabelFrame(self.root, text="脚本文件")
        filebox.grid(row=2, column=0, columnspan=2, sticky="ew", **pad)
        ttk.Button(filebox, text="保存脚本", command=self.save_script).grid(row=0, column=0, **pad)
        ttk.Button(filebox, text="加载脚本", command=self.load_script).grid(row=0, column=1, **pad)
        ttk.Button(filebox, text="清空录制", command=self.clear_events).grid(row=0, column=2, **pad)

        # 日志区
        logbox = ttk.LabelFrame(self.root, text="运行日志")
        logbox.grid(row=3, column=0, columnspan=2, sticky="nsew", **pad)
        self.log_text = tk.Text(logbox, height=12, width=60, state="disabled")
        self.log_text.grid(row=0, column=0, sticky="nsew")

    def _bind_hotkeys(self):
        # F8 开始/停止录制，F9 回放，ESC 停止 —— 全局在回放时用监听实现
        self.root.bind("<F8>", lambda e: self.toggle_record())
        self.root.bind("<F9>", lambda e: self.start_play(1))
        self.root.bind("<Escape>", lambda e: self.stop_all())

    # ------------------------------------------------------------------
    # 日志
    # ------------------------------------------------------------------
    def log(self, msg):
        self.log_text.config(state="normal")
        self.log_text.insert("end", f"[{time.strftime('%H:%M:%S')}] {msg}\n")
        self.log_text.see("end")
        self.log_text.config(state="disabled")

    # ------------------------------------------------------------------
    # 录制
    # ------------------------------------------------------------------
    def toggle_record(self):
        if self.recording:
            self.stop_record()
        else:
            self.start_record()

    def start_record(self):
        if self.playing:
            messagebox.showinfo("提示", "回放进行中，请先停止。")
            return
        self.events = []
        self._last_ts = time.time()
        self.recording = True
        self.btn_record.config(text="■ 停止录制")
        self._start_listeners()
        self.log("开始录制……（F8 或再次点击可停止）")

    def stop_record(self):
        self.recording = False
        self.btn_record.config(text="● 开始录制")
        self._stop_listeners()
        self.log(f"录制结束，共记录 {len(self.events)} 个动作。")

    def _start_listeners(self):
        self.mouse_listener = MouseListener(
            on_click=self._on_mouse_click,
            on_move=self._on_mouse_move if self.record_mouse_move.get() else None,
            on_scroll=self._on_mouse_scroll,
        )
        self.key_listener = KeyboardListener(
            on_press=self._on_key_press,
            on_release=self._on_key_release,
        )
        self.mouse_listener.start()
        self.key_listener.start()

    def _stop_listeners(self):
        if self.mouse_listener:
            self.mouse_listener.stop()
        if self.key_listener:
            self.key_listener.stop()
        self.mouse_listener = None
        self.key_listener = None

    def _push(self, event):
        now = time.time()
        delay = now - self._last_ts if self._last_ts else 0
        self._last_ts = now
        event["delay"] = round(delay, 3)
        self.events.append(event)

    def _on_mouse_click(self, x, y, button, pressed):
        if not self.recording:
            return
        self._push({"type": "click", "x": x, "y": y,
                    "button": button.name, "pressed": pressed})

    def _on_mouse_move(self, x, y):
        if self.recording:
            self._push({"type": "move", "x": x, "y": y})

    def _on_mouse_scroll(self, x, y, dx, dy):
        if self.recording:
            self._push({"type": "scroll", "x": x, "y": y, "dx": dx, "dy": dy})

    def _on_key_press(self, key):
        if self.recording:
            self._push({"type": "key", "key": _key_to_str(key), "pressed": True})

    def _on_key_release(self, key):
        if self.recording:
            self._push({"type": "key", "key": _key_to_str(key), "pressed": False})

    # ------------------------------------------------------------------
    # 回放
    # ------------------------------------------------------------------
    def start_play(self, times=1):
        if self.recording:
            messagebox.showinfo("提示", "正在录制，请先停止录制。")
            return
        if not self.events:
            messagebox.showinfo("提示", "还没有录制任何动作。")
            return
        if self.playing:
            return
        self.playing = True
        self._stop_flag = False
        t = threading.Thread(target=self._play_worker, args=(times,), daemon=True)
        t.start()

    def ask_loop(self):
        if not self.events:
            messagebox.showinfo("提示", "还没有录制任何动作。")
            return
        from tkinter import simpledialog
        n = simpledialog.askinteger("循环回放", "重复次数（0 = 无限循环）：", minvalue=0, initialvalue=2)
        if n is None:
            return
        self.start_play(times=n if n > 0 else 0)

    def _play_worker(self, times):
        speed = max(0.05, float(self.speed_var.get() or 1.0))
        loop = 0
        try:
            while not self._stop_flag:
                for ev in self.events:
                    if self._stop_flag:
                        break
                    time.sleep(max(0, ev.get("delay", 0)) / speed)
                    self._exec_event(ev)
                loop += 1
                self.log(f"完成第 {loop} 轮回放")
                if times != 0 and loop >= times:
                    break
        finally:
            self.playing = False
            self.log("回放结束。")

    def _exec_event(self, ev):
        t = ev.get("type")
        if t == "click":
            btn = ev.get("button", "left")
            self.mouse.position = (ev["x"], ev["y"])
            # 用 press/release 分开更贴近录制
            if ev.get("pressed"):
                self.mouse.press(_str_to_button(btn))
            else:
                self.mouse.release(_str_to_button(btn))
        elif t == "move":
            self.mouse.position = (ev["x"], ev["y"])
        elif t == "scroll":
            self.mouse.position = (ev["x"], ev["y"])
            self.mouse.scroll(ev.get("dx", 0), ev.get("dy", 0))
        elif t == "key":
            k = _str_to_key(ev["key"])
            if k is not None:
                if ev.get("pressed"):
                    self.keyboard.press(k)
                else:
                    self.keyboard.release(k)

    # ------------------------------------------------------------------
    # 停止
    # ------------------------------------------------------------------
    def stop_all(self):
        if self.recording:
            self.stop_record()
        if self.playing:
            self._stop_flag = True
            self.log("正在停止回放……（回放时按 ESC 可立即中止）")

    # ------------------------------------------------------------------
    # 文件
    # ------------------------------------------------------------------
    def save_script(self):
        if not self.events:
            messagebox.showinfo("提示", "没有可保存的内容。")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".json",
            filetypes=[("JSON 脚本", "*.json")])
        if not path:
            return
        data = {"version": 1, "events": self.events}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        self.log(f"脚本已保存到：{path}")

    def load_script(self):
        path = filedialog.askopenfilename(filetypes=[("JSON 脚本", "*.json")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.events = data.get("events", [])
            self.log(f"已加载脚本：{path}，共 {len(self.events)} 个动作。")
        except Exception as e:
            messagebox.showerror("错误", f"加载失败：{e}")

    def clear_events(self):
        if self.playing or self.recording:
            messagebox.showinfo("提示", "请先停止录制/回放。")
            return
        self.events = []
        self.log("已清空录制内容。")


# ----------------------------------------------------------------------
# 键/按钮的序列化与反序列化
# ----------------------------------------------------------------------
def _key_to_str(key):
    if isinstance(key, KeyCode):
        return {"kind": "char", "value": key.char} if key.char else {"kind": "vk", "value": key.vk}
    if isinstance(key, Key):
        return {"kind": "special", "value": key.name}
    return {"kind": "raw", "value": str(key)}


def _str_to_key(d):
    if not isinstance(d, dict):
        return d
    kind = d.get("kind")
    val = d.get("value")
    if kind == "char":
        return val
    if kind == "special":
        return getattr(Key, val, None)
    if kind == "vk":
        return KeyCode.from_vk(val)
    return None


def _str_to_button(name):
    from pynput.mouse import Button
    return getattr(Button, name, Button.left)


# ----------------------------------------------------------------------
def main():
    root = tk.Tk()
    app = EasyMacro(root)

    def on_close():
        app.stop_all()
        time.sleep(0.2)
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    app.log("就绪。快捷键：F8=录制/停止  F9=回放  ESC=停止")
    root.mainloop()


if __name__ == "__main__":
    main()
