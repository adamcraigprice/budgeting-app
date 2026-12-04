"""The showcase videos' pure parts: the story list (in recording order, with the demo state each
one needs), the recording's timeline of kept segments, the ffmpeg commands that cut, encode and
poster them, and the video manifest. No browser and no ffmpeg run here, so tests can check it."""

import json
from dataclasses import dataclass, field

WIDTH = 1280
HEIGHT = 800
FPS = 25
# The showcase page plays each story inline; GitHub Pages serves them as plain files.
STORY_LIMIT_BYTES = 5 * 1024 * 1024
LOOP_LIMIT_BYTES = 2 * 1024 * 1024
STORY_MAX_SECONDS = 62
LOOP_MAX_SECONDS = 10
FIRST_CRF = 20
LOOP_FIRST_CRF = 23
MAX_CRF = 38
CRF_STEP = 2
FADE_SECONDS = 0.4

# The demo state a story starts from. "held_back": a fresh demo with this month's sample
# statements left unimported (seed_demo --hold-back-samples); "fresh": a fresh demo.
HELD_BACK = "held_back"
FRESH = "fresh"


@dataclass(frozen=True)
class Story:
    slug: str
    title: str
    description: str
    start: str  # HELD_BACK or FRESH
    # True when the story changes the demo (an import, a confirmed proposal, a linked bank),
    # so the next story needs a reset first.
    changes_demo: bool
    loop: bool = False

    @property
    def filename(self):
        return f"{self.slug}.mp4"

    @property
    def poster(self):
        return f"{self.slug}.jpg"

    @property
    def limit_bytes(self):
        return LOOP_LIMIT_BYTES if self.loop else STORY_LIMIT_BYTES

    @property
    def max_seconds(self):
        return LOOP_MAX_SECONDS if self.loop else STORY_MAX_SECONDS

    @property
    def first_crf(self):
        return LOOP_FIRST_CRF if self.loop else FIRST_CRF


STORIES = (
    Story(
        "start-of-term",
        "Start of term",
        "Alex drops in December's statements from three banks at once: two CSV exports and a "
        "Wealthsimple PDF. One review shows every row with a cleaned merchant name, a suggested "
        "category and a flag on anything already imported; nothing is added until Alex "
        "confirms, and a whole file can be undone.",
        HELD_BACK,
        True,
    ),
    Story(
        "can-i-spend-this",
        "Can I spend this?",
        "The dashboard answers the everyday question: what's safe to spend today, after "
        "setting money aside for sinking funds and goals. Budgets carry what's left into the "
        "next period, and each fund and goal shows whether it's on track.",
        FRESH,
        False,
    ),
    Story(
        "dashboard-loop",
        "Dashboard",
        "The home dashboard: safe to spend today, the month-end projection, net worth and "
        "insights.",
        FRESH,
        False,
        loop=True,
    ),
    Story(
        "wheres-my-money",
        "Where's my money?",
        "Net worth across chequing, savings, a TFSA and a credit card, in Canadian dollars with "
        "the US dollar account converted at the Bank of Canada rate. The TFSA shows its "
        "holdings and contribution room, and Trends shows where the spending went.",
        FRESH,
        False,
    ),
    Story(
        "got-a-co-op-job",
        "Got a co-op job",
        "Alex tells the AI assistant about a new co-op job in plain words. It proposes the "
        "income and shows the effect on the plan, but changes nothing until Alex confirms; the "
        "change log then records the change as made by the AI.",
        FRESH,
        True,
    ),
    Story(
        "linking-a-bank",
        "Linking a bank",
        "Alex links a bank through Plaid Link (here Plaid's Sandbox) with their own Plaid "
        "keys. Access is read-only: nothing in the app can move money. The shared accounts "
        "then show on Bank connections and under Accounts.",
        FRESH,
        True,
    ),
)
BY_SLUG = {story.slug: story for story in STORIES}


def resets_before(stories):
    """[(story, start state or None)]: the reset each story needs first, None when the demo is
    already as it needs it. The first story always resets; so does any story after one that
    changed the demo or that starts from another state."""
    plan = []
    current = None
    for story in stories:
        if current is None or current != story.start:
            plan.append((story, story.start))
        else:
            plan.append((story, None))
        current = None if story.changes_demo else story.start
    return plan


def select(slugs):
    """The stories named (slugs), in recording order; all of them when none are named."""
    if not slugs:
        return list(STORIES)
    unknown = sorted(set(slugs) - set(BY_SLUG))
    if unknown:
        raise ValueError(f"Unknown stories: {', '.join(unknown)}.")
    return [story for story in STORIES if story.slug in set(slugs)]


@dataclass
class Timeline:
    """The parts of a raw recording to keep, in seconds from its first frame. A story keeps
    everything from `start()` to `stop()` except the stretches between `cut()` and `resume()`
    (an AI turn's wait, a reset between scenes)."""

    segments: list = field(default_factory=list)
    marks: dict = field(default_factory=dict)
    _open: float | None = None

    def start(self, at):
        if self._open is not None:
            raise ValueError("A segment is already open.")
        if self.segments and at < self.segments[-1][1]:
            raise ValueError("Segments must not overlap.")
        self._open = at

    def cut(self, at):
        if self._open is None:
            raise ValueError("No segment is open.")
        if at <= self._open:
            raise ValueError("A segment must have some length.")
        self.segments.append((round(self._open, 3), round(at, 3)))
        self._open = None

    resume = start
    stop = cut

    def mark(self, name, at):
        self.marks[name] = at

    @property
    def duration(self):
        return round(sum(end - start for start, end in self.segments), 3)

    def output_time(self, at):
        """Where raw time `at` lands in the cut video (the nearest kept moment if it was cut)."""
        elapsed = 0.0
        for start, end in self.segments:
            if at < start:
                return round(elapsed, 3)
            if at <= end:
                return round(elapsed + at - start, 3)
            elapsed += end - start
        return round(elapsed, 3)


def filter_graph(segments, fade=FADE_SECONDS, width=WIDTH):
    """An ffmpeg filter_complex that keeps `segments` of input 0 and joins them, scaled to
    `width`, fading in from and out to white, as yuv420p; its output is [out]."""
    if not segments:
        raise ValueError("Nothing to keep.")
    parts = []
    labels = []
    for index, (start, end) in enumerate(segments):
        label = f"v{index}"
        parts.append(
            f"[0:v]fps={FPS},trim=start={start:.3f}:end={end:.3f},setpts=PTS-STARTPTS[{label}]"
        )
        labels.append(f"[{label}]")
    total = sum(end - start for start, end in segments)
    chain = [f"concat=n={len(segments)}:v=1:a=0", f"fps={FPS}", f"scale={width}:-2:flags=lanczos"]
    if fade:
        chain += [
            f"fade=t=in:st=0:d={fade}:color=white",
            f"fade=t=out:st={max(total - fade, 0):.3f}:d={fade}:color=white",
        ]
    chain.append("format=yuv420p")
    parts.append("".join(labels) + ",".join(chain) + "[out]")
    return ";".join(parts)


def concat_list(frames, start, end):
    """An ffmpeg concat-demuxer script that shows each screencast frame from its timestamp
    until the next one, from `start` (the first frame stands in before it arrives) to `end`, all
    in seconds of the same clock. `frames` is [(timestamp, path)] in order. Chrome only sends a
    frame when the page changes, so a still page is one frame with a long duration."""
    frames = [(max(stamp, start), path) for stamp, path in frames if stamp < end]
    if not frames:
        raise ValueError("No frames to join.")
    lines = ["ffconcat version 1.0"]
    times = [start] + [stamp for stamp, _ in frames[1:]] + [end]
    for (_, path), begin, finish in zip(frames, times[:-1], times[1:], strict=True):
        if finish - begin <= 0:
            continue
        lines += [f"file '{path}'", f"duration {finish - begin:.6f}"]
    # The demuxer ignores the last entry's duration unless the file is listed once more.
    lines.append(f"file '{frames[-1][1]}'")
    return "\n".join(lines) + "\n"


def encode_command(source, target, segments, crf, fade=FADE_SECONDS, ffmpeg="ffmpeg"):
    """A concat script of screencast frames in, H.264 MP4 out: silent, yuv420p (plays
    everywhere), moov atom first so the page can start playing before the whole file
    arrives."""
    return [
        ffmpeg,
        "-v",
        "error",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(source),
        "-filter_complex",
        filter_graph(segments, fade),
        "-map",
        "[out]",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "slow",
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(target),
    ]


def poster_command(video, at, target, ffmpeg="ffmpeg"):
    """One frame of the finished MP4 at `at` seconds, as a JPEG."""
    return [
        ffmpeg,
        "-v",
        "error",
        "-y",
        "-ss",
        f"{at:.3f}",
        "-i",
        str(video),
        "-frames:v",
        "1",
        "-q:v",
        "3",
        str(target),
    ]


def next_crf(crf, size, limit):
    """The CRF for another try when a file came out bigger than `limit`, or None when it fits
    (or when the CRF would go past MAX_CRF, where text turns to mush)."""
    if size <= limit:
        return None
    following = crf + CRF_STEP
    return following if following <= MAX_CRF else None


def entry(story, duration, size, crf):
    return {
        "slug": story.slug,
        "file": story.filename,
        "poster": story.poster,
        "title": story.title,
        "description": story.description,
        "loop": story.loop,
        "duration_seconds": round(duration, 1),
        "size_bytes": size,
        "width": WIDTH,
        "height": HEIGHT,
        "crf": crf,
    }


def merge(existing, new):
    """Entries from an earlier run updated by this run's, in story order."""
    by_slug = {item["slug"]: item for item in existing}
    by_slug.update({item["slug"]: item for item in new})
    order = [story.slug for story in STORIES]
    return [by_slug[slug] for slug in order if slug in by_slug]


def to_json(entries, generated_on):
    return json.dumps({"generated_on": generated_on, "videos": entries}, indent=2) + "\n"


def megabytes(size):
    return f"{size / (1024 * 1024):.1f} MB"


def to_markdown(entries, generated_on):
    lines = [
        "# Copia showcase videos",
        "",
        f"Recorded {generated_on} on the made-up demo account (demo@example.com).",
        "",
        "| File | Poster | Title | Length | Size | Story |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for item in entries:
        story = item["description"].replace("|", "\\|")
        title = item["title"] + (" (loop)" if item["loop"] else "")
        lines.append(
            f"| {item['file']} | {item['poster']} | {title} | {item['duration_seconds']} s | "
            f"{megabytes(item['size_bytes'])} | {story} |"
        )
    return "\n".join(lines) + "\n"
