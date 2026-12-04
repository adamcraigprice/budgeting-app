"""The showcase videos' pure parts (scripts/showcase/video.py): the story list and the resets
between stories, the timeline of kept segments, the ffmpeg commands and the manifest. The
recording itself runs against the dev server and is checked by looking at its frames."""

import json
import sys
from pathlib import Path

import pytest

SHOWCASE = Path(__file__).resolve().parent.parent / "scripts" / "showcase"
sys.path.insert(0, str(SHOWCASE))

import record  # noqa: E402
import video  # noqa: E402


def test_the_five_stories_and_the_loop_are_listed_with_unique_files():
    slugs = [story.slug for story in video.STORIES]
    assert slugs == [
        "start-of-term",
        "can-i-spend-this",
        "dashboard-loop",
        "wheres-my-money",
        "got-a-co-op-job",
        "linking-a-bank",
    ]
    assert len({story.filename for story in video.STORIES}) == len(slugs)
    assert [story.slug for story in video.STORIES if story.loop] == ["dashboard-loop"]
    for story in video.STORIES:
        assert story.title and story.description.count(".") >= 2 or story.loop
        assert story.start in (video.HELD_BACK, video.FRESH)


def test_every_story_has_a_recording_script():
    assert set(record.SCRIPTS) == {story.slug for story in video.STORIES}


def test_the_plaid_story_is_last_and_the_import_story_first():
    # Linking a bank adds Plaid's test accounts to every page, and the import story needs the
    # month's statements held back, which the other stories don't want.
    assert video.STORIES[-1].slug == "linking-a-bank"
    assert video.STORIES[0].start == video.HELD_BACK
    assert all(story.start == video.FRESH for story in video.STORIES[1:])


def test_resets_happen_first_after_a_change_and_on_a_new_start_state():
    plan = [(story.slug, start) for story, start in video.resets_before(video.STORIES)]
    assert plan == [
        ("start-of-term", video.HELD_BACK),
        ("can-i-spend-this", video.FRESH),
        ("dashboard-loop", None),
        ("wheres-my-money", None),
        ("got-a-co-op-job", None),
        ("linking-a-bank", video.FRESH),
    ]


def test_a_single_story_always_starts_with_a_reset():
    plan = video.resets_before(video.select(["wheres-my-money"]))
    assert [(story.slug, start) for story, start in plan] == [("wheres-my-money", video.FRESH)]


def test_select_keeps_recording_order_and_refuses_unknown_slugs():
    picked = video.select(["linking-a-bank", "start-of-term"])
    assert [story.slug for story in picked] == ["start-of-term", "linking-a-bank"]
    assert video.select(None) == list(video.STORIES)
    with pytest.raises(ValueError, match="nope"):
        video.select(["nope"])


def test_the_timeline_keeps_segments_and_maps_raw_times():
    timeline = video.Timeline()
    timeline.start(1.0)
    timeline.cut(5.0)
    timeline.resume(20.0)
    timeline.stop(26.5)
    assert timeline.segments == [(1.0, 5.0), (20.0, 26.5)]
    assert timeline.duration == 10.5
    assert timeline.output_time(0.2) == 0.0
    assert timeline.output_time(3.0) == 2.0
    assert timeline.output_time(12.0) == 4.0  # inside the cut: where the video resumes
    assert timeline.output_time(21.0) == 5.0
    assert timeline.output_time(99.0) == 10.5


def test_the_timeline_refuses_overlaps_and_empty_segments():
    timeline = video.Timeline()
    with pytest.raises(ValueError):
        timeline.cut(2.0)
    timeline.start(2.0)
    with pytest.raises(ValueError):
        timeline.start(3.0)
    with pytest.raises(ValueError):
        timeline.cut(2.0)
    timeline.cut(4.0)
    with pytest.raises(ValueError):
        timeline.start(3.0)


def test_filter_graph_trims_joins_scales_and_fades():
    graph = video.filter_graph([(1.0, 5.0), (20.0, 26.5)])
    assert "[0:v]fps=25,trim=start=1.000:end=5.000,setpts=PTS-STARTPTS[v0]" in graph
    assert "[0:v]fps=25,trim=start=20.000:end=26.500,setpts=PTS-STARTPTS[v1]" in graph
    assert "[v0][v1]concat=n=2:v=1:a=0" in graph
    assert "scale=1280:-2" in graph
    assert "fade=t=in:st=0:d=0.4:color=white" in graph
    assert "fade=t=out:st=10.100:d=0.4:color=white" in graph
    assert graph.endswith("format=yuv420p[out]")


def test_a_loop_has_no_fade():
    assert "fade" not in video.filter_graph([(0.5, 8.0)], fade=0)


def test_filter_graph_needs_something_to_keep():
    with pytest.raises(ValueError):
        video.filter_graph([])


def test_concat_list_shows_each_frame_until_the_next():
    frames = [(99.0, "/f/0.jpg"), (100.5, "/f/1.jpg"), (101.0, "/f/2.jpg"), (106.0, "/f/3.jpg")]
    script = video.concat_list(frames, 100.0, 103.0)
    assert script.splitlines() == [
        "ffconcat version 1.0",
        "file '/f/0.jpg'",
        "duration 0.500000",  # stands in from the start until the next frame
        "file '/f/1.jpg'",
        "duration 0.500000",
        "file '/f/2.jpg'",
        "duration 2.000000",  # a still page: one frame until the end
        "file '/f/2.jpg'",
    ]


def test_concat_list_needs_a_frame_before_the_end():
    with pytest.raises(ValueError):
        video.concat_list([(105.0, "/f/0.jpg")], 100.0, 103.0)


def test_encode_command_makes_a_silent_streamable_h264_mp4():
    command = video.encode_command("story.ffconcat", "out.mp4", [(0.0, 3.0)], 22)
    assert command[0] == "ffmpeg"
    assert command[command.index("-f") + 1] == "concat"
    assert command[command.index("-i") + 1] == "story.ffconcat"
    assert command[command.index("-c:v") + 1] == "libx264"
    assert command[command.index("-crf") + 1] == "22"
    assert command[command.index("-pix_fmt") + 1] == "yuv420p"
    assert command[command.index("-movflags") + 1] == "+faststart"
    assert "-an" in command
    assert command[-1] == "out.mp4"


def test_poster_command_takes_one_frame():
    command = video.poster_command("story.mp4", 2.5, "story.jpg")
    assert command[command.index("-ss") + 1] == "2.500"
    assert command[command.index("-frames:v") + 1] == "1"
    assert command[-1] == "story.jpg"


def test_next_crf_raises_quality_loss_only_while_too_big():
    limit = video.STORY_LIMIT_BYTES
    assert video.next_crf(20, limit, limit) is None
    assert video.next_crf(20, limit + 1, limit) == 22
    assert video.next_crf(video.MAX_CRF, limit + 1, limit) is None


def test_limits_differ_for_stories_and_the_loop():
    story = video.BY_SLUG["got-a-co-op-job"]
    loop = video.BY_SLUG["dashboard-loop"]
    assert story.limit_bytes == 5 * 1024 * 1024 and story.max_seconds >= 60
    assert loop.limit_bytes == 2 * 1024 * 1024 and loop.max_seconds == 10
    assert loop.first_crf > story.first_crf


def test_manifest_entry_json_and_markdown():
    story = video.BY_SLUG["got-a-co-op-job"]
    entries = [video.entry(story, 45.84, 3_100_000, 20)]
    data = json.loads(video.to_json(entries, "2026-12-04"))
    assert data["generated_on"] == "2026-12-04"
    assert data["videos"] == [
        {
            "slug": "got-a-co-op-job",
            "file": "got-a-co-op-job.mp4",
            "poster": "got-a-co-op-job.jpg",
            "title": "Got a co-op job",
            "description": story.description,
            "loop": False,
            "duration_seconds": 45.8,
            "size_bytes": 3_100_000,
            "width": 1280,
            "height": 800,
            "crf": 20,
        }
    ]
    markdown = video.to_markdown(entries, "2026-12-04")
    assert "| got-a-co-op-job.mp4 | got-a-co-op-job.jpg | Got a co-op job | 45.8 s | 3.0 MB |" in (
        markdown
    )


def test_merge_updates_by_slug_in_story_order():
    old = [{"slug": "linking-a-bank", "n": 1}, {"slug": "start-of-term", "n": 1}]
    new = [{"slug": "start-of-term", "n": 2}, {"slug": "can-i-spend-this", "n": 2}]
    assert video.merge(old, new) == [
        {"slug": "start-of-term", "n": 2},
        {"slug": "can-i-spend-this", "n": 2},
        {"slug": "linking-a-bank", "n": 1},
    ]


def test_the_overlay_styles_through_the_cssom_and_keeps_the_banner():
    # The app's CSP blocks inline <style>; the overlay only sets element.style. Flash messages
    # (role=status) go, the reconnect banner (also a message list) stays.
    assert "<style" not in record.OVERLAY
    assert "ul.messages[role=status]" in record.OVERLAY
