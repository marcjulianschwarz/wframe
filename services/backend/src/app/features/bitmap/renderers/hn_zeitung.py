"""HN Zeitung renderer — verbatim port of hn_zeitung.py."""

from __future__ import annotations

import asyncio
import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from html import escape
from http.client import HTTPResponse
from typing import ClassVar, cast

from pydantic import BaseModel, ConfigDict

from app.features.bitmap.renderers.base import NATIVE_SIZE, SCALE, Size, html_to_bmp

TOP_N = 4


class Story(BaseModel):
    """The subset of a Hacker News item the front page uses."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="ignore")

    title: str = ""
    url: str = ""
    by: str = ""
    score: int = 0
    descendants: int = 0


class Item(BaseModel):
    """A story as it is rendered."""

    id: int
    title: str = ""
    url: str = ""
    by: str = ""
    score: int = 0
    descendants: int = 0


def fetch_json(url: str, timeout: int = 10) -> object:
    with cast("HTTPResponse", urllib.request.urlopen(url, timeout=timeout)) as r:
        return cast("object", json.loads(r.read()))


def fetch_top_story_ids() -> list[int]:
    ids = cast("list[int]", fetch_json("https://hacker-news.firebaseio.com/v0/topstories.json"))
    return ids[:TOP_N]


def fetch_story(sid: int) -> Story | None:
    raw = fetch_json(f"https://hacker-news.firebaseio.com/v0/item/{sid}.json")
    if not raw:
        return None
    return Story.model_validate(raw)


def process_story(sid: int) -> Item | None:
    try:
        story = fetch_story(sid)
        if not story:
            return None
        return Item(
            id=sid,
            title=story.title,
            url=story.url,
            by=story.by,
            score=story.score,
            descendants=story.descendants,
        )
    except Exception as e:
        print(f"story {sid} fail: {e}")
        return None


def render_html(items: list[Item]) -> str:
    now = datetime.now().strftime("%a %d %b %Y · %H:%M")
    parts = [
        """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=480, initial-scale=1.0">
<title>Hacker News Zeitung</title>
<style>""",
        """
  * { box-sizing: border-box; margin: 0; padding: 0; }
  /* Fill the actual render viewport instead of a fixed 480×800, so the layout
     reflows when the device geometry changes. min-height keeps it growing if the
     stories overflow a short panel. */
  html, body {
    width: 100vw; min-height: 100vh;
    background: #fff; color: #000;
    font-family: sans-serif;
  }
  /* Flex column so the frame stretches to the full viewport height and its
     border reaches the bottom edge on any panel size. */
  body { padding: 26px; min-height: 100vh; display: flex; }
  .frame { border: 2px solid #000; padding: 24px 22px; flex: 1;
    display: flex; flex-direction: column; }
  .masthead {
    text-align: center;
    border-bottom: 2px solid #000;
    padding-bottom: 13px;
    margin-bottom: 18px;
  }
  .masthead .top {
    font-size: 13px; font-weight: 700;
    text-transform: uppercase;
  }
  .masthead h1 {
    font-size: 39px; font-weight: 700;
    line-height: 1; margin: 6px 0 7px;
    text-transform: uppercase;
  }
  .masthead .sub {
    font-size: 13px; font-weight: 700;
    text-transform: uppercase;
  }
  .stories {
    flex: 1;
    display: flex;
    flex-direction: column;
    row-gap: 13px;
  }
  article {
    padding: 0 0 13px;
    display: flex;
    flex-direction: column;
    border-bottom: 2px solid #000;
  }
  article:last-child { border-bottom: none; padding-bottom: 0; }
  article .num {
    font-size: 13px; font-weight: 700;
    text-transform: uppercase;
    margin-bottom: 3px;
  }
  article h2 {
    font-size: 26px; font-weight: 700;
    line-height: 1.0;
    margin-bottom: 6px;
    text-transform: uppercase;
  }
  article .meta {
    font-size: 13px; font-weight: 400;
    margin-bottom: 7px;
    text-transform: uppercase;
  }
  .footer {
    margin-top: 18px; padding-top: 13px;
    border-top: 2px solid #000;
    display: flex; justify-content: space-between;
    font-size: 13px; font-weight: 700;
    text-transform: uppercase;
  }
</style>
</head>
<body>
  <div class="frame">
    <div class="masthead">
      <div class="top">No. """,
    ]
    parts.append(datetime.now().strftime("%j"))
    parts.append("""</div>
      <h1>HN Zeitung</h1>
      <div class="sub">""")
    parts.append(escape(now))
    parts.append("""</div>
    </div>
    <div class="stories">
""")
    for i, it in enumerate(items, 1):
        title = escape(it.title or "(no title)")
        host = ""
        u = it.url
        if u:
            try:
                from urllib.parse import urlparse

                host = urlparse(u).netloc
            except Exception:
                host = ""
        meta = f"{it.score} pts · {it.descendants} c"
        if host:
            meta += f" · {escape(host)}"
        parts.append(f"""      <article>
        <div class="num">No. {i:02d}</div>
        <h2>{title}</h2>
        <div class="meta">{meta}</div>
      </article>
""")
    parts.append(f"""    </div>
    <div class="footer">
      <span>marc-julian.com</span>
      <span>HN · {datetime.now().strftime("%H:%M")}</span>
    </div>
  </div>
</body>
</html>""")
    return "".join(parts)


def _build_items() -> list[Item]:
    ids = fetch_top_story_ids()
    results: dict[int, Item] = {}
    with ThreadPoolExecutor(max_workers=5) as ex:
        futures = {ex.submit(process_story, sid): sid for sid in ids}
        for f in as_completed(futures):
            sid = futures[f]
            r = f.result()
            if r:
                results[sid] = r
    return [results[sid] for sid in ids if sid in results]


class HnZeitungRenderer:
    async def render(self, size: Size = NATIVE_SIZE) -> bytes:
        items = await asyncio.to_thread(_build_items)
        html = render_html(items)
        # Supersample the proportional sans so its antialiased edges survive the
        # 1-bit threshold cleanly.
        return await html_to_bmp(html, size=size, scale=SCALE)
