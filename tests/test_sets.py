"""The list of sets MixClip knows: each video and its job folder, and which one was open last."""
import json

from mixclip.sets import SetList


def test_a_set_is_remembered_with_its_job_folder_next_to_the_video(tmp_path):
    sets = SetList(tmp_path / "sets.json")
    video = tmp_path / "Night One.mp4"
    video.write_bytes(b"v")
    job = sets.add(video)
    assert job.dir == tmp_path / "Night One.mixclip"
    again = SetList(tmp_path / "sets.json").all()
    assert [(s["name"], s["source"], s["job"]) for s in again] == [("Night One", str(video), str(job.dir))]


def test_adding_the_same_video_twice_keeps_one_entry(tmp_path):
    sets = SetList(tmp_path / "sets.json")
    video = tmp_path / "a.mp4"
    video.write_bytes(b"v")
    sets.add(video)
    sets.add(video)
    assert len(sets.all()) == 1


def test_the_last_opened_set_is_remembered(tmp_path):
    sets = SetList(tmp_path / "sets.json")
    for n in ("a", "b"):
        (tmp_path / f"{n}.mp4").write_bytes(b"v")
    a, b = sets.add(tmp_path / "a.mp4"), sets.add(tmp_path / "b.mp4")
    sets.set_last(a)
    assert SetList(tmp_path / "sets.json").last() == a
    assert SetList(tmp_path / "missing.json").last() is None


def test_forgetting_a_set_only_takes_it_off_the_list(tmp_path):
    sets = SetList(tmp_path / "sets.json")
    (tmp_path / "a.mp4").write_bytes(b"v")
    job = sets.add(tmp_path / "a.mp4").ensure()
    (job.dir / "review.json").write_text("{}")
    sets.set_last(job)
    sets.forget(job.dir)
    assert sets.all() == [] and sets.last() is None
    assert (job.dir / "review.json").is_file() and (tmp_path / "a.mp4").is_file()


def test_a_damaged_list_starts_empty_instead_of_failing(tmp_path):
    (tmp_path / "sets.json").write_text("{not json")
    assert SetList(tmp_path / "sets.json").all() == []
    json.loads(json.dumps(SetList(tmp_path / "sets.json").all()))
