from types import SimpleNamespace

from routers.album.album_routes import download_totals


def _file(id, size, kind="image/jpeg"):
    return SimpleNamespace(id=id, size=size, content_type=kind)


def test_totals_leave_out_hidden_photos():
    rows = [_file(1, 10), _file(2, 100), _file(3, 1000, "video/mp4")]
    assert download_totals(rows, {2}) == {"files": 2, "videos": 1, "bytes": 1010}


def test_totals_count_everything_when_nothing_is_hidden():
    rows = [_file(1, 10), _file(2, None), _file(3, 5, None)]
    assert download_totals(rows, set()) == {"files": 3, "videos": 0, "bytes": 15}


def test_hidden_video_drops_out_of_the_video_count():
    rows = [_file(1, 10), _file(2, 500, "video/quicktime")]
    assert download_totals(rows, {2}) == {"files": 1, "videos": 0, "bytes": 10}
