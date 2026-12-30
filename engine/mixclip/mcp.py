"""The connector for AI models: python -m mixclip mcp

An MCP server over standard input and output (JSON-RPC, one message a line), the way Claude, Codex and others start a
tool on this computer. It listens on no port and is only there while the AI app that started it is. What it can do is in
ai.py. MixClip doesn't have to be open: an open window shows the AI's clips within a few seconds.
"""

from __future__ import annotations

import base64
import json
import sys
import traceback
from pathlib import Path

from . import __version__
from .ai import BACKDROPS, AiTools, Refused
from .looks import LOOKS

VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
ABOUT = ("MixClip cuts vertical clips from filmed DJ sets, on the beat. Usual order: list_sets, list_moments, look (see what happens and where the "
         "camera cuts are), make_clip, preview_clip, change_clip until it's right, then export_clips if asked. Clips you make appear in the person's "
         "MixClip as AI PICKs. Keeping and skipping is the person's choice, and you can't do it. Times are seconds into the set.")
NUM, INT, STR = {"type": "number"}, {"type": "integer"}, {"type": "string"}
SET = {"type": "string", "description": "The set's name, from list_sets"}
FRAMING = {"description": 'Where the vertical frame sits, 0 = left edge, 1 = right edge. "follow" (the default) follows the people, shot by shot. A number '
                          'is one still frame. Or a list of shots: {"at": seconds into the clip, "x": position}, plus "to" and "over" (seconds) for a slow '
                          'move. Start a shot on each camera cut that look reports.',
           "anyOf": [{"type": "string", "enum": ["follow"]}, {"type": "number", "minimum": 0, "maximum": 1},
                     {"type": "array", "items": {"type": "object", "properties": {"at": NUM, "x": NUM, "to": NUM, "over": NUM}, "required": ["at", "x"]}}]}
STYLE = {"type": "object", "description": "How the words look. y is their middle, 0 top to 1 bottom. Leave it out for the look's own "
                                                "place: above the picture, or low on it, clear of Instagram's name and caption.",
         "properties": {"font": STR, "size": INT, "color": {"type": "string", "description": "#RRGGBB"}, "backdrop": {"type": "string", "enum": list(BACKDROPS)}, "y": NUM}}
WORDS = {"type": "string", "description": "A line of words on the video for the whole clip (at most 160 letters); empty for none"}
LOOK = {"type": "string", "enum": list(LOOKS),
        "description": "How the picture fills the vertical frame. full (the default): the vertical cut fills it. whole: the whole horizontal picture in front of a "
                       "blurred, darker copy of the clip, words above it. wide: a wider, almost square piece of the picture over that blur, words low on it. "
                       "whole-black, wide-black: the same over plain black. framing still places the vertical cut: in wide the picture keeps its middle."}
NOTE = {"type": "string", "description": "Why you picked it: the person sees this in MixClip"}


def _tool(name, what, props, need=(), writes=False):
    return {"name": name, "description": what, "inputSchema": {"type": "object", "properties": props, "required": list(need), "additionalProperties": False},
            "annotations": {"readOnlyHint": not writes, "destructiveHint": False, "openWorldHint": False}}


TOOLS = [
    _tool("list_sets", "The DJ sets MixClip knows, and whether each is ready to clip.", {}),
    _tool("list_moments", "The moments MixClip found in a set: drops, stops, blends, and crowd moments (hands up).",
          {"set": SET, "type": {"type": "string", "enum": ["drop", "stop", "blend", "crowd"]}, "start": NUM, "end": NUM, "limit": INT}, ["set"]),
    _tool("look", "See a stretch of a set: a sheet of frames marked with their times, and where the video cuts between cameras.",
          {"set": SET, "start": NUM, "end": NUM, "frames": {"type": "integer", "minimum": 1, "maximum": 30}}, ["set", "start", "end"]),
    _tool("list_clips", "The clips AI models have made in a set, and what the person decided about each.", {"set": SET}, ["set"]),
    _tool("make_clip", "Make a clip around a moment. It starts and ends on bar lines (at is moved to the nearest bar).",
          {"set": SET, "at": NUM, "bars_before": INT, "bars_after": INT, "words": WORDS, "words_style": STYLE, "framing": FRAMING, "look": LOOK, "note": NOTE}, ["set", "at"], True),
    _tool("change_clip", "Change a clip an AI made. Leave out what should stay. A new length is framed again unless framing is given.",
          {"set": SET, "id": STR, "bars_before": INT, "bars_after": INT, "words": WORDS, "words_style": STYLE, "framing": FRAMING, "look": LOOK, "note": NOTE}, ["set", "id"], True),
    _tool("preview_clip", "See a clip as it will come out, words included, with the parts Instagram covers in red.",
          {"set": SET, "id": STR, "frames": {"type": "integer", "minimum": 2, "maximum": 24}}, ["set", "id"]),
    _tool("export_clips", "Export AI clips at full quality from the original video, into an 'AI clips' folder. Only when the person wants files.",
          {"set": SET, "ids": {"type": "array", "items": STR, "minItems": 1, "maxItems": 20}}, ["set", "ids"], True),
    _tool("export_status", "How the last export is going, and the files it made.", {}),
]


class Server:
    def __init__(self, tools: AiTools):
        self.t = tools
        self.calls = {**{n: getattr(tools, n) for n in ("list_sets", "list_moments", "look", "list_clips", "make_clip", "change_clip", "preview_clip",
                                                       "export_status")}, "export_clips": tools.export}

    def answer(self, msg) -> dict | None:
        """One message in, its answer out; None for a message that wants none."""
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            return {"jsonrpc": "2.0", "id": msg.get("id") if isinstance(msg, dict) else None, "error": {"code": -32600, "message": "not a request"}}
        if "id" not in msg:
            return None
        method, params = msg["method"], msg.get("params") if isinstance(msg.get("params"), dict) else {}
        reply = {"jsonrpc": "2.0", "id": msg["id"]}
        if method == "initialize":
            asked = params.get("protocolVersion")
            return {**reply, "result": {"protocolVersion": asked if asked in VERSIONS else VERSIONS[0], "capabilities": {"tools": {}},
                                        "serverInfo": {"name": "mixclip", "version": __version__}, "instructions": ABOUT}}
        if method == "ping":
            return {**reply, "result": {}}
        if method == "tools/list":
            return {**reply, "result": {"tools": TOOLS}}
        if method == "tools/call":
            return {**reply, "result": self.call(params.get("name"), params.get("arguments") or {})}
        return {**reply, "error": {"code": -32601, "message": f"no such method: {method}"}}

    def call(self, name, args) -> dict:
        spec = next((t["inputSchema"] for t in TOOLS if t["name"] == name), None)
        try:
            if spec is None:
                raise Refused(f"no such tool: {name}")
            if not isinstance(args, dict):
                raise Refused("arguments must be an object")
            args = {k: v for k, v in args.items() if v is not None}
            odd, gone = [k for k in args if k not in spec["properties"]], [k for k in spec["required"] if k not in args]
            if odd or gone:
                raise Refused("; ".join(([f"unknown: {', '.join(odd)}"] if odd else []) + ([f"missing: {', '.join(gone)}"] if gone else [])))
            if name == "list_moments":
                args = {**args, **{k: _seconds(args[k], k) for k in ("start", "end") if k in args}}
            out = self.calls[name](**args)
        except Refused as e:
            return {"content": [{"type": "text", "text": str(e)}], "isError": True}
        except Exception as e:  # noqa: BLE001  one bad call mustn't end the connection
            traceback.print_exc(file=sys.stderr)
            return {"content": [{"type": "text", "text": f"something went wrong in MixClip: {type(e).__name__}: {e}"}], "isError": True}
        data, picture = out if isinstance(out, tuple) else (out, None)
        content = [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]
        if picture:
            content.append({"type": "image", "data": base64.b64encode(picture).decode(), "mimeType": "image/jpeg"})
        return {"content": content}


def _seconds(v, name):
    from .ai import number

    return number(v, name, 0, 1e6)


def serve(data: Path, stdin=None, stdout=None) -> int:
    inn, out = stdin or sys.stdin.buffer, stdout or sys.stdout.buffer
    if stdout is None:
        sys.stdout = sys.stderr       # a stray print would break the conversation
    server = Server(AiTools(data))
    for raw in inn:
        if not raw.strip():
            continue
        try:
            reply = server.answer(json.loads(raw))
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "not JSON"}}
        if reply is not None:
            out.write(json.dumps(reply, ensure_ascii=False).encode("utf-8") + b"\n")
            out.flush()
    return 0
