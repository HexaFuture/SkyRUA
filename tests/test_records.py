from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from skyrua.records import Records


def test_concurrent_episodes_with_the_same_label(tmp_path, monkeypatch):
    monkeypatch.setattr("skyrua.records.time.strftime", lambda fmt: "20261201T123456")
    ready = Barrier(8)

    def record(number):
        ready.wait(timeout=10)
        run = Records(tmp_path, "same")
        try:
            run.write_text("task.md", str(number))
            return run.dir
        finally:
            run.close()

    with ThreadPoolExecutor(max_workers=8) as pool:
        directories = list(pool.map(record, range(8)))
    name = "same-20261201T123456"
    assert sorted(path.name for path in directories) == [name] + [f"{name}-{index}" for index in range(2, 9)]
    for number, path in enumerate(directories):
        assert (path / "task.md").read_text() == str(number)
        assert (path / "workspace").is_dir()
