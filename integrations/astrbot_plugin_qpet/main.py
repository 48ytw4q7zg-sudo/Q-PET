"""Restricted Q-PET state and action tools for AstrBot's Agent."""
from __future__ import annotations

import os
from typing import Any

import aiohttp
from astrbot.api import FunctionTool, logger
from astrbot.api.event import filter
from astrbot.api.star import Context, Star, register

BASE = os.getenv("Q_PET_BRIDGE_URL", "http://127.0.0.1:17670")
TOKEN = os.getenv("Q_PET_BRIDGE_TOKEN", "")


class _QPetTool(FunctionTool):
    def __init__(self, name: str, description: str, path: str,
                 properties: dict[str, Any] | None = None) -> None:
        super().__init__(name=name, description=description,
                         parameters={"type": "object", "properties": properties or {},
                                     "additionalProperties": False})
        self.path = path

    async def call(self, context, **kwargs) -> str:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as session:
            async with session.post(BASE + self.path, json=kwargs,
                                    headers={"Authorization": "Bearer " + TOKEN}) as response:
                response.raise_for_status()
                return await response.text()


@register("qpet_tools", "Q-PET contributors", "Q-PET restricted cooperation tools", "1.0.0")
class QPetToolsPlugin(Star):
    def __init__(self, context: Context) -> None:
        super().__init__(context)
        self.tools = [
            _QPetTool("qpet_get_state", "Read the current Q-PET role state", "/bridge/v1/pet/state"),
            _QPetTool("qpet_suggest_action", "Request an allowed desktop pet action", "/bridge/v1/pet/actions",
                      {"action": {"type": "string", "enum": ["idle", "attention", "reply"]}}),
        ]

    @filter.on_llm_request()
    async def add_tools(self, event) -> None:
        for tool in self.tools:
            event.add_llm_tools(tool)