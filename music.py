import asyncio
import json
import os

import discord
from discord.ext import commands, tasks
import yt_dlp
import vlc


# Where downloaded songs and the library index live (next to this file).
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SONGS_DIR = os.path.join(BASE_DIR, "songs")
INDEX_FILE = os.path.join(SONGS_DIR, "library.json")


class music(commands.Cog):
  def __init__(self, client):
    self.client = client
    self.player = None          # current VLC player (plays on the host machine)
    self.song_queue = []        # tracks waiting to play: list of {"title", "file"}
    self.channel = None         # text channel for "now playing" / queue updates
    self.lock = asyncio.Lock()  # serialises "decide what to play next"
    os.makedirs(SONGS_DIR, exist_ok=True)

  async def cog_load(self):
    # Start the background watcher that advances the queue when a song ends.
    self.song_watcher.start()

  def cog_unload(self):
    self.song_watcher.cancel()

  # ---------- the song "database" (download-once cache) ----------

  def _load_library(self):
    # Index maps video id -> {"title", "file", "url"}.
    if os.path.exists(INDEX_FILE):
      try:
        with open(INDEX_FILE, "r", encoding="utf-8") as f:
          return json.load(f)
      except (ValueError, OSError):
        return {}
    return {}

  def _save_library(self, library):
    with open(INDEX_FILE, "w", encoding="utf-8") as f:
      json.dump(library, f, ensure_ascii=False, indent=2)

  def _get_or_download(self, url):
    """Return (title, file_path, downloaded). Downloads only if this song
    isn't already in the library. Blocking -> call it in a worker thread."""
    library = self._load_library()

    # Quick metadata lookup (no download yet) to identify the song.
    with yt_dlp.YoutubeDL({"noplaylist": True, "quiet": True}) as ydl:
      info = ydl.extract_info(url, download=False)
      if "entries" in info:
        info = info["entries"][0]
    song_id = info.get("id") or url
    title = info.get("title", "Unknown title")

    # Already in the library and the file is still there -> reuse it.
    entry = library.get(song_id)
    if entry and os.path.exists(entry["file"]):
      return entry["title"], entry["file"], False

    # Never seen before -> download the audio into the songs folder.
    ydl_opts = {
      "format": "bestaudio/best",
      "noplaylist": True,
      "quiet": True,
      "outtmpl": os.path.join(SONGS_DIR, "%(id)s.%(ext)s"),
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
      info = ydl.extract_info(url, download=True)
      if "entries" in info:
        info = info["entries"][0]
      file_path = ydl.prepare_filename(info)
      downloads = info.get("requested_downloads")
      if downloads:
        file_path = downloads[0]["filepath"]

    library[song_id] = {"title": title, "file": file_path, "url": url}
    self._save_library(library)
    return title, file_path, True

  # ---------- playback helpers ----------

  def _start_file(self, file_path):
    if self.player is not None:
      self.player.stop()
    self.player = vlc.MediaPlayer(file_path)
    self.player.play()

  def _is_idle(self):
    if self.player is None:
      return True
    busy = (vlc.State.Playing, vlc.State.Paused, vlc.State.Opening, vlc.State.Buffering)
    return self.player.get_state() not in busy

  def _queue_text(self):
    if not self.song_queue:
      return "The queue is empty."
    lines = ["{0}. {1}".format(i, t["title"]) for i, t in enumerate(self.song_queue, start=1)]
    return "Current queue:\n" + "\n".join(lines)

  # ---------- commands ----------

  @commands.command()
  async def summond(self, ctx):
    await ctx.send("Knock Knock! Is me! Eris-sama!")

  @commands.command()
  async def play(self, ctx, url):
    self.channel = ctx.channel
    await ctx.send("Looking up your song... (I'll download it if it's new, give me a moment)")

    # Resolve + maybe download off the event loop so the bot stays responsive.
    try:
      title, file_path, downloaded = await asyncio.to_thread(self._get_or_download, url)
    except Exception as e:
      await ctx.send("Sorry my dear, I couldn't add that one: {0}".format(e))
      return

    async with self.lock:
      self.song_queue.append({"title": title, "file": file_path})
      started_now = self._is_idle()
      if started_now:
        nxt = self.song_queue.pop(0)
        self._start_file(nxt["file"])
        now_playing = nxt["title"]

    status = "Downloaded and saved" if downloaded else "Found in my library (playing from disk)"
    if started_now:
      head = "{0}: {1}\nNow playing on the host machine: {2}".format(status, title, now_playing)
    else:
      head = "{0}: {1}\nAdded to the queue.".format(status, title)
    await ctx.send(head + "\n\n" + self._queue_text())

  @commands.command()
  async def queue(self, ctx):
    await ctx.send(self._queue_text())

  @commands.command()
  async def pause(self, ctx):
    if self.player is not None:
      self.player.set_pause(1)
    await ctx.send("paused! Babe!")

  @commands.command()
  async def resume(self, ctx):
    if self.player is not None:
      self.player.set_pause(0)
    await ctx.send("resumming! Keep enjoy! I bless you")

  @commands.command()
  async def disconnect(self, ctx):
    self.song_queue.clear()
    if self.player is not None:
      self.player.stop()
    await ctx.send('Keep  praying for me. I shall bless you with my luck! GoodBye!')

  # ---------- background queue advancer ----------

  @tasks.loop(seconds=1)
  async def song_watcher(self):
    try:
      async with self.lock:
        if self.player is None or self.player.get_state() != vlc.State.Ended:
          return
        if not self.song_queue:
          return
        nxt = self.song_queue.pop(0)
        self._start_file(nxt["file"])
      if self.channel is not None:
        await self.channel.send("Now playing on the host machine: {0}".format(nxt["title"]))
    except Exception as e:
      print("song_watcher error:", e)

  @song_watcher.before_loop
  async def before_song_watcher(self):
    await self.client.wait_until_ready()


async def setup(client):
  await client.add_cog(music(client))
