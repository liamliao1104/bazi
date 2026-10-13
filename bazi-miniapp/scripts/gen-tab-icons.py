#!/usr/bin/env python3
"""生成 tabBar 图标（81×81 PNG，普通态 / 选中态各一套）。

小程序 tabBar 只接受图片文件，不能内联 SVG，故用脚本生成以便复现与改色。
配色取自全局主题：普通态 #6E6450（--faint），选中态 #C9A45C（--gold）。

用法：
    python3 scripts/gen-tab-icons.py
"""

from __future__ import annotations

import os
from PIL import Image, ImageDraw

SIZE = 81            # 小程序 tabBar 推荐尺寸
SCALE = 4            # 超采样倍率，缩小后获得平滑边缘
COLOR_NORMAL = (110, 100, 80, 255)   # #6E6450
COLOR_ACTIVE = (201, 164, 92, 255)   # #C9A45C
STROKE = 5

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'src', 'assets', 'tab')


def canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new('RGBA', (SIZE * SCALE, SIZE * SCALE), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img)


def s(v: float) -> float:
    """设计坐标 -> 像素坐标（按超采样倍率放大）"""
    return v * SCALE


def draw_home(d: ImageDraw.ImageDraw, color) -> None:
    """首页：屋脊 + 屋身"""
    w = STROKE * SCALE
    # 屋脊
    d.line([(s(13), s(41)), (s(40.5), s(15)), (s(68), s(41))], fill=color, width=w, joint='curve')
    # 屋身（左侧留出门口）
    d.line([(s(21), s(38)), (s(21), s(67)), (s(60), s(67)), (s(60), s(38))],
           fill=color, width=w, joint='curve')
    # 门口
    d.line([(s(36), s(67)), (s(36), s(52))], fill=color, width=w, joint='curve')


def draw_paipan(d: ImageDraw.ImageDraw, color) -> None:
    """排盘：四柱意象 —— 四根高低错落的竖柱"""
    w = STROKE * SCALE
    tops = [30, 18, 24, 38]   # 各柱顶端 y
    for i, top in enumerate(tops):
        x = 19 + i * 14.5
        d.line([(s(x), s(top)), (s(x), s(63))], fill=color, width=w, joint='curve')
    # 柱底基线
    d.line([(s(12), s(68)), (s(69), s(68))], fill=color, width=w, joint='curve')


def draw_mine(d: ImageDraw.ImageDraw, color) -> None:
    """我的：头 + 肩"""
    w = STROKE * SCALE
    d.ellipse([s(28), s(14), s(53), s(39)], outline=color, width=w)
    d.arc([s(16), s(44), s(65), s(84)], start=180, end=360, fill=color, width=w)


ICONS = {
    'home': draw_home,
    'paipan': draw_paipan,
    'mine': draw_mine,
}


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    for name, painter in ICONS.items():
        for suffix, color in (('', COLOR_NORMAL), ('-active', COLOR_ACTIVE)):
            img, d = canvas()
            painter(d, color)
            img = img.resize((SIZE, SIZE), Image.LANCZOS)
            path = os.path.join(OUT_DIR, f'{name}{suffix}.png')
            img.save(path)
            print('generated', os.path.relpath(path))


if __name__ == '__main__':
    main()
