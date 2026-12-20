# -*- coding: utf-8 -*-
"""黑场淡入 / 淡出转场。

实现方式：
- `install()` 只在真实游戏入口 main() 中调用一次，用包装后的 `pygame.display.flip`
  在每次翻页前叠加当前黑场透明度。这样所有界面循环（主菜单、图鉴、闯关、战斗……）
  都自动获得同一套淡入效果，不需要逐个改造绘制函数。
- `fade_out()` 在当前画面上逐帧压黑并翻页，用于切换界面之前。
- 所有状态只影响显示层，不改变游戏数据或输入事件。
"""
import pygame

FADE_COLOR = (3, 5, 12)


class _TransitionManager:
    def __init__(self):
        self._installed = False
        self._original_flip = None
        self._fade_alpha = 0.0
        self._fade_step = 0.0
        self._active = False
        self._color = FADE_COLOR

    def install(self):
        if self._installed:
            return
        self._original_flip = pygame.display.flip
        manager = self

        def _flip_with_fade():
            window = pygame.display.get_surface()
            if manager._active and window is not None:
                manager._apply_overlay(window, manager._fade_alpha)
                manager._fade_alpha -= manager._fade_step
                if manager._fade_alpha <= 0.0:
                    manager._fade_alpha = 0.0
                    manager._active = False
            manager._original_flip()

        pygame.display.flip = _flip_with_fade
        self._installed = True

    def _apply_overlay(self, surface, alpha):
        alpha = int(round(max(0.0, min(255.0, alpha))))
        if alpha <= 0:
            return
        overlay = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
        overlay.fill((*self._color, alpha))
        surface.blit(overlay, (0, 0))

    def begin_fade_in(self, frames=10, color=FADE_COLOR):
        """下一次翻页从全黑开始，逐帧淡入到当前界面。"""
        self._color = color
        self._fade_alpha = 255.0
        self._fade_step = 255.0 / max(1, int(frames))
        self._active = True

    def fade_out(self, screen, clock, frames=8, color=FADE_COLOR):
        """把当前显示画面淡出到黑场，用于切换界面之前。"""
        self._active = False
        self._fade_alpha = 0.0
        window = pygame.display.get_surface()
        if window is None:
            return
        self._color = color
        original_flip = self._original_flip or pygame.display.flip
        frames = max(1, int(frames))
        for index in range(1, frames + 1):
            self._apply_overlay(window, 255.0 * index / frames)
            original_flip()
            clock.tick(60)
        self._active = False
        self._fade_alpha = 0.0


MANAGER = _TransitionManager()


def install():
    MANAGER.install()


def begin_fade_in(frames=10, color=FADE_COLOR):
    MANAGER.begin_fade_in(frames=frames, color=color)


def fade_out(screen, clock, frames=8, color=FADE_COLOR):
    MANAGER.fade_out(screen, clock, frames=frames, color=color)


def is_active():
    return MANAGER._active


def current_alpha():
    return MANAGER._fade_alpha
