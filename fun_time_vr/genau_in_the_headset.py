from __future__ import annotations

from dataclasses import replace

from funestra.genau import Genau
from funestra.main_hud import ModeHud


class GenauInTheHeadset(Genau):
    def top_block(self) -> ModeHud:
        desktops = super().top_block()
        return replace(desktops, video=self.loading or desktops.video)

